"""색인이 실패해도 메일은 나가야 한다. 메일은 DB 요약으로 만들어 색인과 상관이 없다.

2026-09-22에 색인 timeout이 메일까지 막았다.
"""

from types import SimpleNamespace

import pytest

import scripts.run_collection as run_collection


class _Session:
    def __enter__(self):
        return object()

    def __exit__(self, *exc):
        return False


def test_mail_is_sent_before_indexing_and_index_failure_still_fails_the_task(monkeypatch):
    calls = []
    run = SimpleNamespace(
        id=40, status="completed", window_start=None, window_end=None,
        found_count=64, saved_count=64, summarized_count=63,
    )
    monkeypatch.setattr(run_collection, "get_settings", lambda: SimpleNamespace(news_mail_enabled=True))
    monkeypatch.setattr(run_collection, "SessionLocal", _Session)
    monkeypatch.setattr(run_collection, "execute_news_run", lambda db, settings: run)

    def fake_mail(db, settings, run):
        calls.append("mail")
        return {"sent": True, "article_count": 64}

    def failing_index(db, settings, run_id):
        calls.append("index")
        raise RuntimeError("Ollama 뉴스 임베딩 생성 실패: timed out")

    monkeypatch.setattr(run_collection, "send_news_mail", fake_mail)
    monkeypatch.setattr(run_collection, "index_news_rag_after_collection", failing_index)

    with pytest.raises(RuntimeError):
        run_collection.run_news()

    assert calls == ["mail", "index"]
