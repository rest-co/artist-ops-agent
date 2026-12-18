import json
import re
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import WikiChange, WikiDocument
from app.services.ollama import chat
from app.services.wiki_chat import answer_wiki_question
from app.services.wiki_service import check_document


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_latest_wiki_changes",
            "description": "현재 문서에서 최근 감지된 변경사항을 조회합니다.",
            "parameters": {
                "type": "object",
                "properties": {"document_id": {"type": "integer"}},
                "required": ["document_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_wiki_changes",
            "description": "현재 위키 문서를 지금 다시 수집해 변경사항을 확인합니다.",
            "parameters": {
                "type": "object",
                "properties": {"document_id": {"type": "integer"}},
                "required": ["document_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_wiki_document",
            "description": "저장된 위키 문서에서 사용자의 질문과 관련된 내용을 검색합니다.",
            "parameters": {
                "type": "object",
                "properties": {
                    "document_id": {"type": "integer"},
                    "query": {"type": "string"},
                },
                "required": ["document_id", "query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_wiki_change",
            "description": "최근 위키 변경의 중요도와 검토 필요 여부를 설명합니다.",
            "parameters": {
                "type": "object",
                "properties": {
                    "document_id": {"type": "integer"},
                    "change_id": {"type": "integer"},
                },
                "required": ["document_id"],
            },
        },
    },
]


ChatClient = Callable[..., dict]


def _route_explicit_intent(message: str, document_id: int | None) -> dict | None:
    normalized = " ".join(message.lower().split())

    if any(
        phrase in normalized
        for phrase in ("지금 다시 확인", "다시 확인", "새로 확인", "재확인")
    ):
        return {
            "name": "check_wiki_changes",
            "arguments": {"document_id": document_id},
            "content": "",
        }

    if "변경" in normalized and any(
        word in normalized for word in ("중요", "중요도", "검토")
    ):
        return {
            "name": "analyze_wiki_change",
            "arguments": {"document_id": document_id},
            "content": "",
        }

    if "변경" in normalized and any(
        word in normalized for word in ("최근", "변경사항", "바뀐", "달라진", "내용")
    ):
        return {
            "name": "get_latest_wiki_changes",
            "arguments": {"document_id": document_id},
            "content": "",
        }

    document_query_markers = (
        "논란",
        "사건 사고",
        "원문",
        "문서",
        "학력",
        "군 복무",
        "병역",
        "슈퍼스타",
        "콘서트",
        "내용",
        "찾아",
        "어디에",
    )
    if any(marker in normalized for marker in document_query_markers):
        return {
            "name": "search_wiki_document",
            "arguments": {"document_id": document_id, "query": message},
            "content": "",
        }

    return None


def select_tool(
    message: str,
    context: dict,
    settings: Settings,
    *,
    chat_client: ChatClient = chat,
) -> dict:
    """명시적 의도는 결정적으로, 애매한 의도만 Function Calling으로 선택한다."""
    document_id = context.get("document_id")
    # 작은 로컬 모델의 Tool 오분류와 장시간 reasoning을 피하는 fast path다.
    explicit_route = _route_explicit_intent(message, document_id)
    if explicit_route is not None:
        return explicit_route

    document_name = context.get("document_name") or "알 수 없음"
    provider, base_url, model = settings.generation_endpoint(settings.ollama_model)
    system = (
        "당신은 아티스트 위키 운영 에이전트입니다. 사용자 요청을 처리할 때 필요한 "
        "함수를 하나 선택하세요. 문서 내용 질문은 search_wiki_document, 최근 변경 조회는 "
        "get_latest_wiki_changes, 즉시 재확인은 check_wiki_changes, 변경 중요도 질문은 "
        "analyze_wiki_change를 사용하세요. 도구가 필요 없는 인사만 직접 답하세요. "
        f"현재 페이지: {context.get('page', 'unknown')}, 현재 문서 ID: {document_id}, "
        f"현재 문서명: {document_name}."
    )
    options = {"tools": TOOLS}
    if provider != "ollama":
        options["provider"] = provider
    payload = chat_client(
        base_url,
        model,
        [
            {"role": "system", "content": system},
            {"role": "user", "content": message},
        ],
        **options,
    )
    response_message = payload.get("message", {})
    tool_calls = response_message.get("tool_calls") or []
    if not tool_calls:
        return {
            "name": None,
            "arguments": {},
            "content": response_message.get("content", "").strip(),
        }

    function = tool_calls[0].get("function", {})
    arguments = function.get("arguments") or {}
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError:
            arguments = {}
    if document_id is not None:
        arguments["document_id"] = document_id
    return {
        "name": function.get("name"),
        "arguments": arguments,
        "content": response_message.get("content", "").strip(),
    }


def _referenced_subdocument_name(message: str) -> str | None:
    match = re.search(
        r"([0-9A-Za-z가-힣._()-]+/[0-9A-Za-z가-힣 _().-]+?)\s*문서",
        message,
    )
    return match.group(1).strip() if match else None


def _latest_change(db: Session, document_id: int, change_id: int | None = None):
    query = select(WikiChange).where(WikiChange.document_id == document_id)
    if change_id is not None:
        query = query.where(WikiChange.id == change_id)
    return db.scalar(
        query.order_by(WikiChange.detected_at.desc(), WikiChange.id.desc()).limit(1)
    )


def run_agent_chat(
    db: Session,
    message: str,
    context: dict,
    settings: Settings,
    *,
    chat_client: ChatClient = chat,
) -> dict:
    """현재 페이지 컨텍스트 안에서 선택한 Wiki Tool을 실행한다."""
    selected = select_tool(
        message,
        context,
        settings,
        chat_client=chat_client,
    )
    name = selected["name"]
    arguments = selected["arguments"]
    if name is None:
        return {
            "answer": selected["content"] or "요청을 이해하지 못했습니다.",
            "sources": [],
            "tool_name": None,
        }

    document_id = arguments.get("document_id")
    if document_id is None:
        return {
            "answer": "현재 문서를 확인할 수 없습니다.",
            "sources": [],
            "tool_name": name,
        }
    document = db.get(WikiDocument, document_id)
    if document is None:
        return {
            "answer": "등록된 문서를 찾을 수 없습니다.",
            "sources": [],
            "tool_name": name,
        }

    if name == "search_wiki_document":
        referenced_name = _referenced_subdocument_name(message)
        if referenced_name:
            referenced_document = db.scalar(
                select(WikiDocument).where(WikiDocument.name == referenced_name)
            )
            if referenced_document is None:
                return {
                    "answer": (
                        f"현재 RAG에는 별도 문서 '{referenced_name}'가 색인되어 있지 않습니다. "
                        "따라서 그 하위 문서의 상세 내용은 아직 답할 수 없습니다. "
                        f"현재 저장된 '{document.name}' 본문에 남아 있는 관련 언급만 검색할 수 있습니다."
                    ),
                    "sources": [],
                    "tool_name": name,
                }
            document_id = referenced_document.id

        result = answer_wiki_question(
            db,
            document_id,
            arguments.get("query") or message,
            settings,
        )
        return {**result, "tool_name": name}

    if name == "check_wiki_changes":
        result = check_document(db, document, settings)
        return {
            "answer": result["summary"],
            "sources": [],
            "tool_name": name,
        }

    change = _latest_change(db, document_id, arguments.get("change_id"))
    if change is None:
        return {
            "answer": "저장된 변경사항이 없습니다.",
            "sources": [],
            "tool_name": name,
        }
    if name == "get_latest_wiki_changes":
        answer = f"최근 변경: {change.summary}"
    elif name == "analyze_wiki_change":
        answer = (
            f"중요도는 {change.importance}입니다. {change.reason}"
            + (" 확인이 필요합니다." if change.needs_review else "")
        )
    else:
        answer = "지원하지 않는 도구가 선택되었습니다."
    return {"answer": answer, "sources": [], "tool_name": name}
