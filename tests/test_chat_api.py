from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from app.database import Base, get_db
from app.main import app
from app.models import WikiDocument


def build_client(*, raise_server_exceptions: bool = True):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(WikiDocument(id=1, name="A아티스트", url="https://example.com/wiki"))
        db.commit()

    def override_db():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    return TestClient(app, raise_server_exceptions=raise_server_exceptions)


def test_wiki_ask_returns_grounded_sources(monkeypatch):
    import app.routers.wiki as wiki_router

    def fake_answer(_db, document_id, question, _settings):
        assert document_id == 1
        assert question == "군 복무 내용 있어?"
        return {
            "found": True,
            "answer": "네, 군 복무 내용이 있습니다.",
            "sources": [
                {
                    "section": "군 복무",
                    "content": "군에 입대하여 복무하였다.",
                    "snapshot_id": 1,
                    "collected_at": "2026-07-31T08:59:56+00:00",
                    "score": 0.9,
                    "keyword_score": 0.5,
                    "vector_score": 0.95,
                }
            ],
        }

    monkeypatch.setattr(wiki_router, "answer_wiki_question", fake_answer)
    with build_client() as client:
        response = client.post(
            "/wiki/ask",
            json={"document_id": 1, "question": "군 복무 내용 있어?"},
        )
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["sources"][0]["section"] == "군 복무"


def test_wiki_ask_returns_502_when_ollama_chat_times_out(monkeypatch):
    import app.routers.wiki as wiki_router

    def failing_answer(*_args, **_kwargs):
        raise RuntimeError("Ollama 채팅 호출 실패: timed out")

    monkeypatch.setattr(wiki_router, "answer_wiki_question", failing_answer)
    with build_client(raise_server_exceptions=False) as client:
        response = client.post(
            "/wiki/ask",
            json={"document_id": 1, "question": "군 복무 내용 있어?"},
        )
    app.dependency_overrides.clear()

    assert response.status_code == 502
    assert "timed out" in response.json()["detail"]
