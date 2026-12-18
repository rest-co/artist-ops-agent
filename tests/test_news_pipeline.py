from app.config import Settings
from app.services import news_pipeline


def test_execute_news_run_passes_news_keyword_to_article_fetcher(monkeypatch):
    captured = {}

    def fake_run_news_collection(_db, **kwargs):
        captured.update(kwargs)
        return None

    monkeypatch.setattr(news_pipeline, "run_news_collection", fake_run_news_collection)

    news_pipeline.execute_news_run(
        None,
        Settings(
            news_keyword="A아티스트",
            naver_api_client_id="client",
            naver_api_client_secret="secret",
        ),
    )

    assert captured["article_fetcher"].keywords["keyword"] == "A아티스트"


def test_index_after_collection_redoes_this_run_and_sweeps_up_older_gaps(monkeypatch):
    """이번 run 은 다시 색인하고, 예전에 끊겨 빠진 기사도 함께 집는다(ADR-0037).

    수집은 끝난 run 의 빠진 본문·요약을 나중에 채우기도 해서 이번 run 은 다시
    만들어야 한다. 지우고 나면 "벡터 없는 기사"가 되므로 같은 호출이 예전 누락까지
    쓸어 담는다. 예전에는 `run_id` 로만 돌아 누락이 영영 남았다.
    """
    from datetime import datetime

    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session

    from app.database import Base
    from app.models import NewsArticle, NewsChunk, NewsRun

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all(
            [
                NewsRun(id=1, keyword="A아티스트", status="completed",
                        window_start=datetime(2026, 10, 17), window_end=datetime(2026, 10, 18)),
                NewsRun(id=2, keyword="A아티스트", status="completed",
                        window_start=datetime(2026, 12, 17), window_end=datetime(2026, 12, 18)),
            ]
        )
        db.add_all(
            [
                NewsArticle(id=10, run_id=1, title="예전 기사", link="https://news.example/10",
                            published_at=datetime(2026, 10, 17, 9, 0), body="본문"),
                NewsArticle(id=20, run_id=2, title="이번 기사", link="https://news.example/20",
                            published_at=datetime(2026, 12, 17, 9, 0), body="본문"),
            ]
        )
        # 이번 run(2) 만 색인돼 있고, 예전 run(1) 은 색인이 끊겨 빠져 있는 상태.
        db.add(NewsChunk(article_id=20, chunk_index=0, embedding=b"\x00" * 4,
                         embedding_model="qwen3-embedding:0.6b"))
        db.commit()

        settings = Settings(news_embedding_model="qwen3-embedding:0.6b")
        monkeypatch.setattr(
            news_pipeline,
            "embed_news_texts",
            lambda texts, *_args, **_kwargs: [[0.5] for _ in texts],
        )
        result = news_pipeline.index_news_rag_after_collection(db, settings, run_id=2)

        indexed = sorted(row.article_id for row in db.scalars(select(NewsChunk)).all())

    assert result["indexed_articles"] == 2
    assert indexed == [10, 20]
