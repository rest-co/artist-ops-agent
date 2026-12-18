from datetime import datetime

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.database import Base
from app.models import NewsArticle, NewsMailLog, NewsRun
from app.services.news_mailer import (
    NewsMailError,
    build_newsletter_html,
    group_by_representative,
    send_news_mail,
)


def make_settings(**overrides) -> Settings:
    values = {
        "naver_email": "sender@naver.com",
        "naver_password": "app-password",
        "mail_to": None,
    }
    values.update(overrides)
    return Settings(**values)


def build_db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return engine


def seed_run(db: Session, *, status: str = "completed", article_count: int = 2) -> NewsRun:
    run = NewsRun(
        keyword="테스트가수",
        window_start=datetime(2026, 8, 16),
        window_end=datetime(2026, 8, 17),
        status=status,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    for index in range(article_count):
        db.add(
            NewsArticle(
                run_id=run.id,
                title=f"기사 {index + 1}",
                description="설명",
                link=f"https://news.example/{index + 1}",
                published_at=datetime(2026, 8, 16, 10, index),
                summary="1. 기사 핵심 이슈\n중심 사건입니다.",
            )
        )
    db.commit()
    return run


class Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, settings, recipients, subject, html):
        self.calls.append({"recipients": recipients, "subject": subject, "html": html})


def test_recipients_default_to_sender_when_mail_to_is_empty():
    assert make_settings().mail_recipients() == ["sender@naver.com"]


def test_recipients_split_on_comma():
    settings = make_settings(mail_to="a@example.com, b@example.com")
    assert settings.mail_recipients() == ["a@example.com", "b@example.com"]


def test_group_by_representative_puts_lead_first():
    lead = NewsArticle(id=1, run_id=1, title="대표", link="x", published_at=datetime(2026, 8, 16))
    member = NewsArticle(
        id=2, run_id=1, title="관련", link="y", published_at=datetime(2026, 8, 16),
        representative_article_id=1,
    )
    solo = NewsArticle(id=3, run_id=1, title="단독", link="z", published_at=datetime(2026, 8, 16))

    groups = group_by_representative([lead, member, solo])

    assert [[item.id for item in group] for group in groups] == [[1, 2], [3]]


def test_build_newsletter_html_escapes_titles():
    article = NewsArticle(
        id=1, run_id=1, title="<script>", link="https://news.example/1",
        published_at=datetime(2026, 8, 16), summary="요약",
    )
    html = build_newsletter_html(
        "가수", datetime(2026, 8, 16), datetime(2026, 8, 17), [[article]]
    )
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_send_news_mail_sends_once_and_records_log():
    engine = build_db()
    recorder = Recorder()
    with Session(engine) as db:
        run = seed_run(db)

        first = send_news_mail(db, make_settings(), run, sender=recorder)
        second = send_news_mail(db, make_settings(), run, sender=recorder)

        assert first["sent"] is True
        assert first["article_count"] == 2
        assert second["sent"] is False
        assert "이미 발송" in second["reason"]
        assert len(recorder.calls) == 1
        assert db.scalar(select(NewsMailLog).where(NewsMailLog.run_id == run.id)) is not None


def test_send_news_mail_skips_when_no_articles():
    engine = build_db()
    recorder = Recorder()
    with Session(engine) as db:
        run = seed_run(db, article_count=0)

        result = send_news_mail(db, make_settings(), run, sender=recorder)

        assert result["sent"] is False
        assert "기사가 없습니다" in result["reason"]
        assert recorder.calls == []


def test_send_news_mail_skips_when_run_not_completed():
    engine = build_db()
    recorder = Recorder()
    with Session(engine) as db:
        run = seed_run(db, status="failed")

        result = send_news_mail(db, make_settings(), run, sender=recorder)

        assert result["sent"] is False
        assert recorder.calls == []


def test_send_news_mail_requires_credentials():
    engine = build_db()
    with Session(engine) as db:
        run = seed_run(db)
        settings = make_settings(naver_email=None, naver_password=None)

        with pytest.raises(NewsMailError, match="메일 설정"):
            send_news_mail(db, settings, run, sender=Recorder())
