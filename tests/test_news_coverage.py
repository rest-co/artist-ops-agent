from datetime import date, datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import NewsArticle, NewsRun
from app.routers.agent import _route
from app.services.news_coverage import answer_coverage_question, is_coverage_question
from app.services.news_search_service import extract_date_range

TODAY = date(2026, 8, 20)


def build_db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return engine


def seed(db: Session, day: int, *, articles: int, status: str = "completed") -> NewsRun:
    run = NewsRun(
        keyword="가수",
        window_start=datetime(2026, 8, day),
        window_end=datetime(2026, 8, day + 1),
        status=status,
        found_count=articles,
        saved_count=articles,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    for index in range(articles):
        db.add(
            NewsArticle(
                run_id=run.id,
                title=f"기사 {index}",
                description="",
                link=f"https://news.example/{day}-{index}",
                published_at=datetime(2026, 8, day, 10, index),
            )
        )
    db.commit()
    return run


# --- 날짜 인식 -------------------------------------------------------------


def test_extract_date_range_reads_day_without_year():
    """사람은 보통 연도를 빼고 말한다."""
    result = extract_date_range("8월 19일 뉴스 수집되었어?", today=TODAY)

    assert result.start == date(2026, 8, 19)
    assert result.end == date(2026, 8, 20)


def test_extract_date_range_uses_last_year_when_this_year_would_be_future():
    result = extract_date_range("12월 30일 기사 있어?", today=TODAY)

    assert result.start == date(2025, 12, 30)


def test_extract_date_range_reads_relative_words():
    assert extract_date_range("어제 뉴스 알려줘", today=TODAY).start == date(2026, 8, 19)
    assert extract_date_range("오늘 뉴스 알려줘", today=TODAY).start == date(2026, 8, 20)


def test_extract_date_range_keeps_recent_n_days_over_bare_day():
    """`최근 3일`의 3일을 날짜로 집어가면 안 된다."""
    result = extract_date_range("최근 3일 뉴스 알려줘", today=TODAY)

    assert result.start == date(2026, 8, 18)
    assert result.end == date(2026, 8, 21)


def test_extract_date_range_still_reads_explicit_year():
    result = extract_date_range("2026년 8월 19일 뉴스", today=TODAY)

    assert result.start == date(2026, 8, 19)


# --- 수집 상태 질문 ---------------------------------------------------------


def test_coverage_question_is_detected_and_routed():
    assert is_coverage_question("8월 19일 뉴스 수집되었어?") is True
    assert is_coverage_question("A아티스트 결혼했어?") is False
    assert _route("8월 19일 뉴스 수집되었어?") == "coverage"


def test_coverage_answer_counts_saved_articles():
    engine = build_db()
    with Session(engine) as db:
        seed(db, 19, articles=23)

        result = answer_coverage_question(db, "8월 19일 뉴스 수집되었어?", today=TODAY)

        assert "수집됐습니다" in result["answer"]
        assert "23건" in result["answer"]
        assert result["tool_name"] == "check_news_coverage"


def test_coverage_answer_separates_zero_articles_from_no_run():
    engine = build_db()
    with Session(engine) as db:
        seed(db, 18, articles=0)

        collected = answer_coverage_question(db, "8월 18일 뉴스 수집됐어?", today=TODAY)
        missing = answer_coverage_question(db, "8월 15일 뉴스 수집됐어?", today=TODAY)

        assert "한 건도 없었습니다" in collected["answer"]
        assert "아직 수집하지 않았습니다" in missing["answer"]


def test_coverage_answer_reports_failed_run():
    engine = build_db()
    with Session(engine) as db:
        seed(db, 17, articles=2, status="failed")

        result = answer_coverage_question(db, "8월 17일 수집됐어?", today=TODAY)

        assert "failed" in result["answer"]


def test_coverage_answer_without_date_lists_recent_runs():
    engine = build_db()
    with Session(engine) as db:
        seed(db, 18, articles=2)
        seed(db, 19, articles=23)

        result = answer_coverage_question(db, "뉴스 몇 건 모았어?", today=TODAY)

        assert "최근 수집 현황" in result["answer"]
        assert "23건" in result["answer"]
        assert "합계 25건" in result["answer"]
