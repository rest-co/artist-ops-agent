"""후속 질문이 검색 전에 완성되는지 본다.

재작성을 넣은 이유가 `검색어는 사용자 문장 그대로다`였다. 그래서 검사할 것은
`모델이 뭐라고 답했나`가 아니라 `검색 함수에 무엇이 들어갔나`다.
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from app.config import get_settings
from app.database import Base, get_db
from app.main import app
from app.models import ChatMessage, WikiDocument
from app.services.question_rewrite import rewrite_question


def build_client():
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
    return TestClient(app), engine


def test_follow_up_question_is_completed_before_search(monkeypatch):
    import app.routers.agent as agent_router

    monkeypatch.setattr(
        agent_router,
        "rewrite_question",
        lambda message, history, settings: (
            "A아티스트이 Sparkle을 언제 불렀어?" if history else message
        ),
    )
    searched = []

    def fake_wiki(_db, message, _settings, _context):
        searched.append(message)
        return {"answer": "2018년입니다.", "sources": [{"section": "음반"}]}

    monkeypatch.setattr(agent_router, "_wiki", fake_wiki)

    client, _ = build_client()
    with client:
        first = client.post(
            "/api/agent/chat",
            json={"message": "위키에 jpop 노래 있어?", "context": {"page": "wiki"}},
        ).json()
        second = client.post(
            "/api/agent/chat",
            json={
                "message": "언제 불렀어?",
                "conversation_id": first["conversation_id"],
                "context": {"page": "wiki"},
            },
        ).json()

    # 첫 질문은 기록이 없으니 원문 그대로, 후속 질문은 완성된 문장으로 검색된다.
    assert searched == ["위키에 jpop 노래 있어?", "A아티스트이 Sparkle을 언제 불렀어?"]
    assert "question" not in first
    assert second["question"] == "A아티스트이 Sparkle을 언제 불렀어?"
    assert second["conversation_id"] == first["conversation_id"]


def test_history_is_read_before_the_new_question_is_stored(monkeypatch):
    """방금 받은 질문이 자기 자신의 대화 기록에 섞이면 안 된다."""
    import app.routers.agent as agent_router

    seen = []

    def spy(message, history, _settings):
        seen.append([item["content"] for item in history])
        return message

    monkeypatch.setattr(agent_router, "rewrite_question", spy)
    monkeypatch.setattr(
        agent_router,
        "_wiki",
        lambda _db, message, _s, _c: {"answer": "응", "sources": [{"section": "활동"}]},
    )

    client, _ = build_client()
    with client:
        first = client.post(
            "/api/agent/chat", json={"message": "위키 변경 알려줘", "context": {}}
        ).json()
        client.post(
            "/api/agent/chat",
            json={
                "message": "그거 중요해?",
                "conversation_id": first["conversation_id"],
                "context": {},
            },
        )

    assert seen[0] == []
    assert seen[1] == ["위키 변경 알려줘", "응"]


def test_history_keeps_only_recent_turns():
    from app.routers.agent import _recent_history

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        for i in range(5):
            db.add(ChatMessage(conversation_id="c1", role="user", content=f"질문{i}"))
            db.add(ChatMessage(conversation_id="c1", role="assistant", content=f"답변{i}"))
        db.add(ChatMessage(conversation_id="other", role="user", content="남의 대화"))
        db.commit()
        history = _recent_history(db, "c1", turns=3)

    # 한 턴은 질문과 답변 두 줄이다. 다른 대화는 섞이지 않는다.
    assert [item["content"] for item in history] == [
        "질문2", "답변2", "질문3", "답변3", "질문4", "답변4",
    ]


def test_rewrite_skips_the_model_without_history():
    """첫 질문에는 모델을 부르지 않는다. 불렀다면 settings 접근에서 터진다."""
    assert rewrite_question("최신 뉴스 알려줘", [], None) == "최신 뉴스 알려줘"


def test_rewrite_falls_back_to_the_original_on_bad_output(monkeypatch):
    """재작성은 보조 단계다. 모델이 답변이나 설명을 내놓으면 원문으로 검색한다."""
    import app.services.question_rewrite as module

    history = [{"role": "user", "content": "위키 변경 알려줘"}]
    settings = get_settings()

    monkeypatch.setattr(
        module, "chat", lambda *a, **k: {"message": {"content": "  \n "}}
    )
    assert rewrite_question("그거 중요해?", history, settings) == "그거 중요해?"

    monkeypatch.setattr(
        module, "chat", lambda *a, **k: {"message": {"content": "가" * 201}}
    )
    assert rewrite_question("그거 중요해?", history, settings) == "그거 중요해?"

    def boom(*a, **k):
        raise RuntimeError("프록시 없음")

    monkeypatch.setattr(module, "chat", boom)
    assert rewrite_question("그거 중요해?", history, settings) == "그거 중요해?"


def test_rewrite_takes_the_first_line_only(monkeypatch):
    import app.services.question_rewrite as module

    monkeypatch.setattr(
        module,
        "chat",
        lambda *a, **k: {
            "message": {"content": '"위키 변경이 중요해?"\n\n설명: 대명사를 바꿨습니다.'}
        },
    )
    rewritten = rewrite_question(
        "그거 중요해?", [{"role": "user", "content": "위키 변경 알려줘"}], get_settings()
    )
    assert rewritten == "위키 변경이 중요해?"
