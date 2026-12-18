"""수집 상태를 묻는 질문에 DB를 세어서 답한다.

`8월 19일 뉴스 수집되었어?` 같은 질문은 기사 내용을 찾는 질문이 아니라
시스템 상태를 묻는 질문이다. 그런데 이런 질문까지 RAG로 보내면, 검색이
비슷해 보이는 기사 몇 건을 집어오고 모델이 그걸로 추측해서 답한다.
실제로 8월 19일 기사가 23건 있는데도 `없습니다`라고 단정한 적이 있다.

찾을 게 아니라 세면 되는 질문이다. 그래서 여기서는 모델을 쓰지 않는다.
"""

import re
from datetime import date, datetime, time

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import NewsArticle, NewsRun
from app.services.news_search_service import extract_date_range

COVERAGE_MARKERS = (
    "수집됐", "수집되었", "수집 됐", "수집 되었", "수집했", "수집 했",
    "수집 현황", "수집됨", "수집 여부", "모았", "모아졌",
    "몇 건", "몇건", "몇 개", "몇개", "얼마나 있",
    "저장됐", "저장되었", "색인됐", "색인되었",
)


def is_coverage_question(message: str) -> bool:
    """수집 여부나 건수를 묻는 질문인지 본다."""
    return any(marker in message for marker in COVERAGE_MARKERS)


def _payload(answer: str) -> dict:
    return {
        "answer": answer,
        "articles": [],
        "group_articles": [],
        "sources": [],
        "tool_name": "check_news_coverage",
    }


def _count_articles(db: Session, start: date, end: date) -> int:
    return db.scalar(
        select(func.count(NewsArticle.id)).where(
            NewsArticle.published_at >= datetime.combine(start, time.min),
            NewsArticle.published_at < datetime.combine(end, time.min),
        )
    ) or 0


def _find_run(db: Session, start: date, end: date) -> NewsRun | None:
    """그 날짜를 담당한 수집 실행을 찾는다."""
    return db.scalar(
        select(NewsRun)
        .where(
            NewsRun.window_start >= datetime.combine(start, time.min),
            NewsRun.window_start < datetime.combine(end, time.min),
        )
        .order_by(NewsRun.id.desc())
        .limit(1)
    )


def _describe_day(db: Session, start: date, end: date) -> str:
    run = _find_run(db, start, end)
    count = _count_articles(db, start, end)
    label = f"{start:%Y년 %m월 %d일}"

    if run is None:
        return f"{label}은 아직 수집하지 않았습니다."
    if run.status != "completed":
        detail = f" (사유: {run.error_message})" if run.error_message else ""
        return f"{label} 수집은 {run.status} 상태로 끝났습니다{detail}. 저장된 기사는 {count}건입니다."
    if count == 0:
        return f"{label}은 수집을 마쳤지만 해당 키워드 기사가 한 건도 없었습니다."
    return (
        f"{label} 뉴스는 수집됐습니다. 기사 {count}건이 저장되어 있고, "
        f"수집은 {run.started_at:%m월 %d일 %H:%M}에 실행됐습니다."
    )


def _describe_recent(db: Session, limit: int = 7) -> str:
    runs = list(
        db.scalars(select(NewsRun).order_by(NewsRun.window_end.desc(), NewsRun.id.desc()).limit(limit))
    )
    if not runs:
        return "아직 뉴스를 수집한 적이 없습니다."

    lines = []
    for run in reversed(runs):
        count = _count_articles(db, run.window_start.date(), run.window_end.date())
        state = "완료" if run.status == "completed" else run.status
        lines.append(f"- {run.window_start:%m월 %d일}: 기사 {count}건 ({state})")
    total = sum(
        _count_articles(db, run.window_start.date(), run.window_end.date()) for run in runs
    )
    return "최근 수집 현황입니다.\n" + "\n".join(lines) + f"\n합계 {total}건입니다."


def answer_coverage_question(db: Session, question: str, *, today: date | None = None) -> dict:
    """수집 여부·건수를 DB에서 세어 답한다. 모델을 쓰지 않는다."""
    date_range = extract_date_range(question, today=today)
    if date_range.start and date_range.end:
        span = (date_range.end - date_range.start).days
        if span == 1:
            return _payload(_describe_day(db, date_range.start, date_range.end))
        count = _count_articles(db, date_range.start, date_range.end)
        last = date_range.end
        return _payload(
            f"{date_range.start:%Y년 %m월 %d일}부터 {last:%m월 %d일} 직전까지 "
            f"저장된 기사는 {count}건입니다."
        )
    return _payload(_describe_recent(db))
