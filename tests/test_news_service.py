from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import NewsArticle, NewsRun
from app.services.news_service import (
    NewsCandidate,
    previous_day_window,
    run_news_collection,
)


KST = ZoneInfo("Asia/Seoul")


def test_previous_day_window_at_midnight_uses_half_open_kst_range():
    start_at, end_at = previous_day_window(datetime(2026, 8, 3, 0, 0, tzinfo=KST))

    assert start_at == datetime(2026, 8, 2, 0, 0, tzinfo=KST)
    assert end_at == datetime(2026, 8, 3, 0, 0, tzinfo=KST)


def test_previous_day_window_stays_on_calendar_boundaries_when_run_is_late():
    start_at, end_at = previous_day_window(datetime(2026, 8, 3, 0, 7, tzinfo=KST))

    assert start_at == datetime(2026, 8, 2, 0, 0, tzinfo=KST)
    assert end_at == datetime(2026, 8, 3, 0, 0, tzinfo=KST)


def test_run_news_collection_persists_article_summary_and_window():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    captured = {}

    def searcher(keyword, start_at, end_at):
        captured.update(keyword=keyword, start_at=start_at, end_at=end_at)
        return [
            NewsCandidate(
                title="A아티스트, 새 디지털 싱글 발표",
                description="새 싱글 발매 소식",
                link="https://news.example/1",
                original_link="https://publisher.example/1",
                published_at=datetime(2026, 8, 2, 9, 30, tzinfo=KST),
            )
        ]

    def summarizer(summary_input):
        captured["summary_input"] = summary_input
        return "구조화 요약"

    with Session(engine, expire_on_commit=False) as db:
        run = run_news_collection(
            db,
            keyword="A아티스트",
            run_at=datetime(2026, 8, 3, 0, 7, tzinfo=KST),
            searcher=searcher,
            article_fetcher=lambda _: "A아티스트이 새 디지털 싱글을 발표했다.",
            summarizer=summarizer,
        )
        article = db.scalar(select(NewsArticle))

    assert {key: captured[key] for key in ("keyword", "start_at", "end_at")} == {
        "keyword": "A아티스트",
        "start_at": datetime(2026, 8, 2, 0, 0, tzinfo=KST),
        "end_at": datetime(2026, 8, 3, 0, 0, tzinfo=KST),
    }
    assert run.status == "completed"
    assert (run.found_count, run.saved_count, run.summarized_count) == (1, 1, 1)
    assert article.title == "A아티스트, 새 디지털 싱글 발표"
    assert article.body == "A아티스트이 새 디지털 싱글을 발표했다."
    assert article.summary == "구조화 요약"
    assert captured["summary_input"] == (
        "기사 제목: A아티스트, 새 디지털 싱글 발표\n"
        "기사 설명: 새 싱글 발매 소식\n\n"
        "기사 본문:\nA아티스트이 새 디지털 싱글을 발표했다."
    )


def test_run_news_collection_assigns_representative_to_related_articles():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    candidates = [
        NewsCandidate(
            title="주우재·A아티스트, 우리들의 발라드2 합류",
            description="A아티스트과 주우재가 탑백귀 대표단으로 합류한다.",
            link="https://news.example/ballad-1",
            original_link=None,
            published_at=datetime(2026, 8, 2, 10, 0, tzinfo=KST),
        ),
        NewsCandidate(
            title="주우재XA아티스트, 우발라2 새 탑백귀 대표단 확정",
            description="우리들의 발라드2 새 시즌 대표단 합류 소식이다.",
            link="https://news.example/ballad-2",
            original_link=None,
            published_at=datetime(2026, 8, 2, 9, 0, tzinfo=KST),
        ),
        NewsCandidate(
            title="임영웅, 산골총각 영웅 마지막회",
            description="A아티스트은 과거 게스트 명단에만 언급됐다.",
            link="https://news.example/hero",
            original_link=None,
            published_at=datetime(2026, 8, 2, 8, 0, tzinfo=KST),
        ),
    ]

    with Session(engine, expire_on_commit=False) as db:
        run_news_collection(
            db,
            keyword="A아티스트",
            run_at=datetime(2026, 8, 3, 0, 7, tzinfo=KST),
            searcher=lambda *_: candidates,
            article_fetcher=lambda _: "기사 본문",
            summarizer=lambda _: "요약",
        )
        articles = list(db.scalars(select(NewsArticle).order_by(NewsArticle.id)))

    assert [article.representative_article_id for article in articles] == [None, 1, None]


def test_run_news_collection_keeps_fetched_article_when_summary_fails():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    candidate = NewsCandidate(
        title="A아티스트, 새 디지털 싱글 발표",
        description="새 싱글 발매 소식",
        link="https://news.example/failing-summary",
        original_link="https://publisher.example/failing-summary",
        published_at=datetime(2026, 8, 2, 9, 30, tzinfo=KST),
    )

    with Session(engine, expire_on_commit=False) as db:
        with pytest.raises(RuntimeError, match="LLM timeout"):
            run_news_collection(
                db,
                keyword="A아티스트",
                run_at=datetime(2026, 8, 3, 0, 7, tzinfo=KST),
                searcher=lambda *_: [candidate],
                article_fetcher=lambda _: "저장되어야 하는 기사 본문",
                summarizer=lambda _: (_ for _ in ()).throw(RuntimeError("LLM timeout")),
            )

        article = db.scalar(select(NewsArticle))
        run = db.scalar(select(NewsRun))

    assert article is not None
    assert article.body == "저장되어야 하는 기사 본문"
    assert article.summary is None
    assert run.status == "failed"
    assert (run.found_count, run.saved_count, run.summarized_count) == (1, 1, 0)
    assert "LLM timeout" in run.error_message


def test_run_news_collection_fills_missing_summary_on_retry():
    """중간에 실패해 요약이 비어 있는 기사는 다시 돌릴 때 채운다."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    candidate = NewsCandidate(
        title="기사",
        description="설명",
        link="https://news.example/1",
        original_link=None,
        published_at=datetime(2026, 8, 16, 9, 0, tzinfo=KST),
    )
    run_at = datetime(2026, 8, 17, 3, 0, tzinfo=KST)
    summarize_calls = []

    def summarizer(text):
        summarize_calls.append(text)
        return "요약 결과"

    with Session(engine) as db:
        # 1차: 요약 단계에서 실패한 상황을 만든다.
        def failing_summarizer(text):
            raise RuntimeError("요약 실패")

        try:
            run_news_collection(
                db,
                keyword="가수",
                searcher=lambda *_: [candidate],
                article_fetcher=lambda link: "본문",
                summarizer=failing_summarizer,
                run_at=run_at,
            )
        except RuntimeError:
            pass

        saved = db.scalar(select(NewsArticle).where(NewsArticle.link == candidate.link))
        assert saved is not None
        assert saved.body == "본문"
        assert saved.summary is None

        # 2차: 같은 범위를 다시 돌리면 저장은 건너뛰고 요약만 채운다.
        run = run_news_collection(
            db,
            keyword="가수",
            searcher=lambda *_: [candidate],
            article_fetcher=lambda link: "본문",
            summarizer=summarizer,
            run_at=run_at,
        )

        db.refresh(saved)
        assert saved.summary == "요약 결과"
        assert run.status == "completed"
        assert len(summarize_calls) == 1
        assert db.scalar(select(func.count(NewsArticle.id))) == 1


def test_run_news_collection_retries_missing_body_for_completed_run():
    """완료 상태라도 본문이 비어 있으면 본문과 요약을 다시 채운다."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    candidate = NewsCandidate(
        title="기사",
        description="설명",
        link="https://news.example/missing-body",
        original_link=None,
        published_at=datetime(2026, 8, 16, 9, 0, tzinfo=KST),
    )
    run_at = datetime(2026, 8, 17, 3, 0, tzinfo=KST)
    fetch_calls = []

    with Session(engine) as db:
        run = NewsRun(
            keyword="가수",
            window_start=datetime(2026, 8, 16, tzinfo=KST),
            window_end=datetime(2026, 8, 17, tzinfo=KST),
            status="completed",
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        db.add(
            NewsArticle(
                run_id=run.id,
                title=candidate.title,
                description=candidate.description,
                link=candidate.link,
                original_link=candidate.original_link,
                published_at=candidate.published_at,
                body=None,
                summary=None,
            )
        )
        db.commit()

        def fetcher(link):
            fetch_calls.append(link)
            return "본문"

        result = run_news_collection(
            db,
            keyword="가수",
            run_at=run_at,
            searcher=lambda *_: [candidate],
            article_fetcher=fetcher,
            summarizer=lambda _: "요약 결과",
        )
        article = db.scalar(select(NewsArticle).where(NewsArticle.link == candidate.link))

    assert result.status == "completed"
    assert article.body == "본문"
    assert article.summary == "요약 결과"
    assert fetch_calls == [candidate.link]
