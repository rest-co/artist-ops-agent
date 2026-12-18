import json
from collections.abc import Callable

from sqlalchemy.orm import Session

from app.config import Settings
from app.services.ollama import chat
from app.services.wiki_rag import search_document


NOT_FOUND_ANSWER = "현재 저장된 문서에서는 해당 내용을 찾지 못했습니다."


ChatClient = Callable[..., dict]


def _source_prompt(sources: list[dict]) -> str:
    blocks = []
    for index, source in enumerate(sources, start=1):
        blocks.append(
            f"[{index}] {source['section']}\n"
            f"스냅샷 시각: {source['collected_at']}\n"
            f"내용: {source['content']}"
        )
    return "\n\n".join(blocks)


def generate_grounded_answer(
    question: str,
    sources: list[dict],
    base_url: str,
    model: str,
    *,
    chat_client: ChatClient = chat,
    provider: str = "ollama",
) -> dict:
    """검색 source만 사용해 답하고 모델이 인용한 source 번호를 검증한다."""
    if not sources:
        return {"found": False, "answer": NOT_FOUND_ANSWER, "sources": []}

    messages = [
        {
            "role": "system",
            "content": (
                "검색 결과에 답이 명시되어 있으면 found=true, 없으면 found=false입니다. "
                "검색 결과 밖의 지식은 사용하지 말고 추측하지 마세요. "
                "JSON만 반환하세요: found(boolean), answer(한국어 문자열), "
                "source_indexes(근거 번호의 정수 배열)."
            ),
        },
        {
            "role": "user",
            "content": f"질문: {question}\n\n검색 결과:\n{_source_prompt(sources)}",
        },
    ]
    try:
        options = {"json_format": True}
        if provider != "ollama":
            options["provider"] = provider
        payload = chat_client(
            base_url,
            model,
            messages,
            **options,
        )
        result = json.loads(payload["message"]["content"])
    # 모델 장애를 `문서에 근거가 없음`으로 가장하지 않는다. 호출 계층이 502 등
    # 시스템 오류로 표현할 수 있도록 Ollama RuntimeError는 그대로 전파한다.
    except RuntimeError:
        raise
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        return {"found": False, "answer": NOT_FOUND_ANSWER, "sources": []}

    if not result.get("found"):
        return {"found": False, "answer": NOT_FOUND_ANSWER, "sources": []}

    cited = []
    for raw_index in result.get("source_indexes", []):
        if isinstance(raw_index, int) and 1 <= raw_index <= len(sources):
            source = sources[raw_index - 1]
            if source not in cited:
                cited.append(source)
    answer = str(result.get("answer", "")).strip()
    if not answer or not cited:
        return {"found": False, "answer": NOT_FOUND_ANSWER, "sources": []}
    return {"found": True, "answer": answer, "sources": cited}


def answer_wiki_question(
    db: Session,
    document_id: int,
    question: str,
    settings: Settings,
) -> dict:
    sources = search_document(
        db,
        document_id,
        question,
        settings.ollama_base_url,
        settings.ollama_embedding_model,
        limit=settings.rag_result_limit,
    )
    provider, base_url, model = settings.generation_endpoint(settings.ollama_model)
    return generate_grounded_answer(
        question,
        sources,
        base_url,
        model,
        provider=provider,
    )
