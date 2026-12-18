from datetime import datetime

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.database import Base
from app.models import NewsArticle, NewsChunk
from app.services.news_rag_service import (
    article_to_document,
    build_article_chunks,
    index_news_articles,
    pack_embedding,
    rebuild_news_articles,
    search_news_chunks,
)


def article(**overrides) -> NewsArticle:
    values = {
        "id": 869,
        "run_id": 1,
        "title": "A아티스트, 새 디지털 싱글 발표",
        "description": "신곡 발매 소식",
        "link": "https://news.example/869",
        "original_link": "https://publisher.example/869",
        "published_at": datetime(2026, 8, 5, 9, 30),
        "body": "A아티스트이 새 디지털 싱글을 발표했다.",
        "summary": "신곡을 발표했다.",
        "representative_article_id": None,
    }
    values.update(overrides)
    return NewsArticle(**values)


def test_article_to_document_uses_article_content_and_metadata_only_for_identifiers():
    document = article_to_document(article())

    assert document.page_content == (
        "제목: A아티스트, 새 디지털 싱글 발표\n"
        "요약: 신곡을 발표했다.\n"
        "본문: A아티스트이 새 디지털 싱글을 발표했다."
    )
    assert document.metadata == {
        "article_id": 869,
        "title": "A아티스트, 새 디지털 싱글 발표",
        "published_at": "2026-08-05T09:30:00",
        "link": "https://news.example/869",
        "original_link": "https://publisher.example/869",
        "representative_article_id": None,
        "news_group_id": 869,
    }
    assert "869" not in document.page_content


def test_build_article_chunks_keeps_short_article_as_single_chunk():
    chunks = build_article_chunks(article())

    assert len(chunks) == 1
    assert chunks[0].page_content.startswith("제목: A아티스트, 새 디지털 싱글 발표")
    assert chunks[0].metadata["article_id"] == 869
    assert chunks[0].metadata["news_group_id"] == 869
    assert chunks[0].metadata["chunk_index"] == 0


def test_build_article_chunks_preserves_group_metadata_for_every_long_article_chunk():
    chunks = build_article_chunks(
        article(
            id=870,
            representative_article_id=869,
            body="신곡 발매 일정과 콘서트 준비 소식. " * 100,
        ),
        chunk_size=180,
        chunk_overlap=30,
    )

    assert len(chunks) > 1
    assert [chunk.metadata["chunk_index"] for chunk in chunks] == list(range(len(chunks)))
    assert {chunk.metadata["article_id"] for chunk in chunks} == {870}
    assert {chunk.metadata["news_group_id"] for chunk in chunks} == {869}


def memory_db() -> Session:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return Session(engine)


def chunk_rows(db: Session) -> list[tuple[int, int]]:
    return sorted(
        (row.article_id, row.chunk_index) for row in db.scalars(select(NewsChunk)).all()
    )


def test_index_news_articles_skips_already_indexed_article_chunks():
    with memory_db() as db:
        db.add(article())
        db.commit()

        embedder = lambda texts: [[0.1, 0.2] for _ in texts]
        first = index_news_articles(db, embedder=embedder, model="embed")
        second = index_news_articles(db, embedder=embedder, model="embed")

        assert first == {"indexed_articles": 1, "indexed_chunks": 1, "skipped_articles": 0}
        assert second == {"indexed_articles": 0, "indexed_chunks": 0, "skipped_articles": 1}
        assert chunk_rows(db) == [(869, 0)]


def test_index_news_articles_replaces_existing_chunks_when_requested():
    with memory_db() as db:
        db.add(article(body="첫 번째 본문"))
        db.commit()
        index_news_articles(db, embedder=lambda texts: [[0.1] for _ in texts], model="embed")

        db.get(NewsArticle, 869).body = "수정된 본문"
        db.commit()
        result = index_news_articles(
            db,
            embedder=lambda texts: [[0.2] for _ in texts],
            model="embed",
            replace_existing=True,
        )

        assert result == {"indexed_articles": 1, "indexed_chunks": 1, "skipped_articles": 0}
        assert chunk_rows(db) == [(869, 0)]
        stored = db.scalars(select(NewsChunk)).one()
        assert stored.embedding == pack_embedding([0.2])


def test_index_news_articles_picks_up_articles_an_earlier_run_missed():
    """색인이 중간에 끊겨 빠진 기사를 다음 호출이 스스로 줍는다(ADR-0037).

    예전에는 색인이 `run_id` 단위로 돌아서, 그 수집에서 끊기면 다음 수집이 자기
    run 만 보고 지나갔다. 118번 중 3번이 끊겨 48건이 검색에서 사라져 있었다.
    """
    with memory_db() as db:
        db.add_all([article(), article(id=870, link="https://news.example/870", run_id=1)])
        db.commit()

        calls = []

        def flaky(texts):
            calls.append(texts)
            if len(calls) == 2:
                raise RuntimeError("임베딩이 끊겼다")
            return [[0.1] for _ in texts]

        with pytest.raises(RuntimeError):
            index_news_articles(db, embedder=flaky, model="embed")
        assert chunk_rows(db) == [(869, 0)]

        healed = index_news_articles(
            db, embedder=lambda texts: [[0.1] for _ in texts], model="embed"
        )

        assert healed["indexed_articles"] == 1
        assert chunk_rows(db) == [(869, 0), (870, 0)]


def test_index_news_articles_reindexes_when_the_embedding_model_changed():
    with memory_db() as db:
        db.add(article())
        db.commit()
        index_news_articles(db, embedder=lambda texts: [[0.1] for _ in texts], model="old-embed")

        result = index_news_articles(
            db, embedder=lambda texts: [[0.9] for _ in texts], model="new-embed"
        )

        # 옛 모델로 색인된 기사는 "건너뛴 것"이 아니라 "다시 만들 것"이다.
        assert result == {"indexed_articles": 1, "indexed_chunks": 1, "skipped_articles": 0}
        stored = db.scalars(select(NewsChunk)).one()
        assert stored.embedding_model == "new-embed"
        assert stored.embedding == pack_embedding([0.9])


def test_rebuild_news_articles_clears_every_chunk_before_indexing():
    with memory_db() as db:
        db.add(article())
        db.commit()
        index_news_articles(db, embedder=lambda texts: [[0.1] for _ in texts], model="embed")
        db.add(NewsChunk(article_id=869, chunk_index=7, embedding=b"", embedding_model="embed"))
        db.commit()

        result = rebuild_news_articles(
            db, embedder=lambda texts: [[0.1] for _ in texts], model="embed"
        )

        assert result == {"indexed_articles": 1, "indexed_chunks": 1, "skipped_articles": 0}
        assert chunk_rows(db) == [(869, 0)]


def test_search_news_chunks_ranks_by_squared_l2_distance():
    with memory_db() as db:
        db.add_all(
            [
                article(),
                article(id=870, link="https://news.example/870"),
                article(id=871, link="https://news.example/871"),
            ]
        )
        db.add_all(
            [
                NewsChunk(article_id=869, chunk_index=0,
                          embedding=pack_embedding([1.0, 0.0]), embedding_model="embed"),
                NewsChunk(article_id=870, chunk_index=0,
                          embedding=pack_embedding([0.0, 1.0]), embedding_model="embed"),
                NewsChunk(article_id=871, chunk_index=0,
                          embedding=pack_embedding([0.6, 0.8]), embedding_model="embed"),
            ]
        )
        db.commit()

        matches = search_news_chunks(db, [0.0, 1.0], model="embed", limit=3)

        assert [match["metadata"]["article_id"] for match in matches] == [870, 871, 869]
        assert matches[0]["distance"] == pytest.approx(0.0, abs=1e-5)
        assert matches[1]["distance"] == pytest.approx(0.4, abs=1e-5)
        assert matches[2]["distance"] == pytest.approx(2.0, abs=1e-5)


def test_search_news_chunks_only_looks_inside_the_asked_date_window():
    """날짜 질문은 SQL WHERE 로 거른다.

    chroma 에서는 `$gte` 에 ISO 문자열을 넘겨 1.5.9 가 거부했고, 날짜가 든 뉴스
    질문이 전부 500 으로 떨어졌다(ADR-0037).
    """
    with memory_db() as db:
        db.add_all(
            [
                article(published_at=datetime(2026, 11, 20, 9, 0)),
                article(id=870, link="https://news.example/870",
                        published_at=datetime(2026, 11, 25, 9, 0)),
            ]
        )
        db.add_all(
            [
                NewsChunk(article_id=869, chunk_index=0,
                          embedding=pack_embedding([1.0, 0.0]), embedding_model="embed"),
                NewsChunk(article_id=870, chunk_index=0,
                          embedding=pack_embedding([1.0, 0.0]), embedding_model="embed"),
            ]
        )
        db.commit()

        matches = search_news_chunks(
            db,
            [1.0, 0.0],
            model="embed",
            limit=10,
            start=datetime(2026, 11, 20),
            end=datetime(2026, 11, 21),
        )

        assert [match["metadata"]["article_id"] for match in matches] == [869]


def test_embed_news_texts_sends_long_articles_in_small_batches(monkeypatch):
    """긴 기사 조각을 한 번에 보내면 Ollama가 timeout에 걸린다(2026-09-22, 18조각)."""
    import app.services.wiki_rag as wiki_rag
    from app.services.news_rag_service import embed_news_texts

    sent = []

    class Response:
        def __init__(self, batch):
            self.batch = batch

        def raise_for_status(self):
            pass

        def json(self):
            return {"embeddings": [[0.1] for _ in self.batch]}

    def fake_post(url, json, timeout):
        sent.append(len(json["input"]))
        return Response(json["input"])

    monkeypatch.setattr(wiki_rag.httpx, "post", fake_post)

    vectors = embed_news_texts([f"조각 {i}" for i in range(18)], "http://ollama", "embed")

    assert len(vectors) == 18
    assert sent == [4, 4, 4, 4, 2]


def test_search_news_chunks_ignores_vectors_from_another_embedding_model():
    """모델 교체 중에는 옛 벡터와 새 벡터가 섞여 있다(ADR-0037).

    차원이 다르면 reshape 가 터지고, 차원이 같아도 다른 모델끼리의 거리는 뜻이 없다.
    """
    with memory_db() as db:
        db.add_all([article(), article(id=870, link="https://news.example/870")])
        db.add_all(
            [
                NewsChunk(article_id=869, chunk_index=0,
                          embedding=pack_embedding([1.0, 0.0]), embedding_model="new-embed"),
                NewsChunk(article_id=870, chunk_index=0,
                          embedding=pack_embedding([1.0, 0.0, 0.0, 0.0]),
                          embedding_model="old-embed"),
            ]
        )
        db.commit()

        matches = search_news_chunks(db, [1.0, 0.0], model="new-embed", limit=10)

        assert [match["metadata"]["article_id"] for match in matches] == [869]
