from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.database import Base
from app.models import WikiDocument
from app.services.wiki_agent import run_agent_chat, select_tool


def test_select_tool_routes_document_content_questions_without_llm():
    def should_not_call_llm(*_args, **_kwargs):
        raise AssertionError("명백한 문서 검색 질문에서 LLM Tool 선택을 호출하면 안 됩니다.")

    context = {"page": "wiki", "document_id": 1, "document_name": "A아티스트"}
    settings = Settings()

    for message in [
        "논란 같은 건 어떤 것이 있었어?",
        "원문에는 자세한 내용은 A아티스트/논란 및 사건 사고 문서를 참고하십시오. 라고 있던데? 넌 없어?",
    ]:
        selected = select_tool(
            message,
            context,
            settings,
            chat_client=should_not_call_llm,
        )
        assert selected["name"] == "search_wiki_document"
        assert selected["arguments"] == {"document_id": 1, "query": message}


def test_select_tool_routes_explicit_operation_intents_without_llm():
    def should_not_call_llm(*_args, **_kwargs):
        raise AssertionError("명백한 운영 명령에서 LLM Tool 선택을 호출하면 안 됩니다.")

    context = {"page": "wiki", "document_id": 1, "document_name": "A아티스트"}
    settings = Settings()
    cases = {
        "최근 변경된 내용 알려줘": "get_latest_wiki_changes",
        "지금 다시 확인해줘": "check_wiki_changes",
        "이 변경이 중요해?": "analyze_wiki_change",
    }

    for message, expected_tool in cases.items():
        selected = select_tool(
            message,
            context,
            settings,
            chat_client=should_not_call_llm,
        )
        assert selected["name"] == expected_tool
        assert selected["arguments"]["document_id"] == 1


def test_select_tool_uses_ollama_function_call_and_page_document_id():
    def fake_chat(_base_url, _model, messages, **kwargs):
        assert kwargs["tools"]
        assert "현재 문서 ID: 1" in messages[0]["content"]
        return {
            "message": {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "function": {
                            "name": "search_wiki_document",
                            "arguments": {
                                "document_id": 999,
                                "query": "군 복무 내용 있어?",
                            },
                        }
                    }
                ],
            }
        }

    selected = select_tool(
        "알아서 처리해줘",
        {"page": "wiki", "document_id": 1, "document_name": "A아티스트"},
        Settings(),
        chat_client=fake_chat,
    )

    assert selected["name"] == "search_wiki_document"
    assert selected["arguments"]["document_id"] == 1
    assert selected["arguments"]["query"] == "군 복무 내용 있어?"


def test_select_tool_returns_direct_answer_without_tool_call():
    def fake_chat(*_args, **_kwargs):
        return {"message": {"role": "assistant", "content": "무엇을 도와줄까?"}}

    selected = select_tool(
        "안녕",
        {"page": "wiki", "document_id": 1, "document_name": "A아티스트"},
        Settings(),
        chat_client=fake_chat,
    )

    assert selected == {"name": None, "arguments": {}, "content": "무엇을 도와줄까?"}


def test_agent_reports_referenced_subdocument_is_not_indexed(monkeypatch):
    import app.services.wiki_agent as wiki_agent

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    def should_not_generate_answer(*_args, **_kwargs):
        raise AssertionError("미등록 하위 문서 질문을 LLM 답변 생성으로 넘기면 안 됩니다.")

    monkeypatch.setattr(wiki_agent, "answer_wiki_question", should_not_generate_answer)
    with Session(engine) as db:
        db.add(WikiDocument(id=1, name="A아티스트", url="https://example.com/roy-kim"))
        db.commit()
        result = run_agent_chat(
            db,
            "원문에는 자세한 내용은 A아티스트/논란 및 사건 사고 문서를 참고하십시오. 라고 있던데? 넌 없어?",
            {"page": "wiki", "document_id": 1, "document_name": "A아티스트"},
            Settings(),
        )

    assert result["tool_name"] == "search_wiki_document"
    assert result["sources"] == []
    assert "A아티스트/논란 및 사건 사고" in result["answer"]
    assert "색인되어 있지 않습니다" in result["answer"]
