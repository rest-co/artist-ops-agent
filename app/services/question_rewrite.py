"""후속 질문을 혼자 읽어도 뜻이 통하는 문장으로 바꾼다.

검색어는 사용자가 쓴 문장 그대로 쓰인다(`wiki_agent._route_explicit_intent`,
`news_search_service`). 그래서 `언제 불렀어?` 같은 후속 질문은 대화 기록을
답변 프롬프트에 붙여도 해결되지 않는다. 검색이 먼저 엉뚱한 문단을 집어오고,
모델은 그 엉뚱한 근거로 답한다.

고치는 지점은 검색 앞이다. 질문 자체를 완성시키면 라우팅·검색·답변이 모두
같은 문장을 본다. 답변 프롬프트를 고치는 쪽은 경로마다 손대야 한다.
"""

import logging

from app.config import Settings
from app.services.ollama import chat

logger = logging.getLogger(__name__)

SYSTEM = (
    "직전 대화를 보고 마지막 질문을 혼자 읽어도 뜻이 통하는 한국어 문장으로 "
    "바꿔 주세요. 대명사와 생략된 말을 앞 대화에 나온 표현으로 채우세요. "
    "이미 혼자 읽어도 되는 질문이면 그대로 두세요. "
    "질문에 답하지 말고, 설명을 붙이지 말고, 바뀐 질문 한 줄만 쓰세요."
)

# 재작성 결과가 이보다 길면 질문이 아니라 답변이나 설명이다.
MAX_LENGTH = 200


def rewrite_question(message: str, history: list[dict], settings: Settings) -> str:
    """대화 기록이 없으면 모델을 부르지 않는다. 첫 질문은 이미 혼자 선다."""
    if not history:
        return message

    provider, base_url, model = settings.generation_endpoint(settings.ollama_model)
    options = {"provider": provider} if provider != "ollama" else {}
    lines = "\n".join(f"{item['role']}: {item['content']}" for item in history)
    try:
        payload = chat(
            base_url,
            model,
            [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": f"{lines}\n\n마지막 질문: {message}"},
            ],
            timeout=30,
            **options,
        )
    except Exception as exc:
        # 재작성은 보조 단계다. 실패했다고 질문에 답하지 못할 이유는 없다.
        logger.warning("질문 재작성 실패, 원문으로 검색한다: %s", exc)
        return message

    content = (payload.get("message") or {}).get("content") or ""
    rewritten = content.strip().splitlines()[0].strip().strip('"').strip() if content.strip() else ""
    if not rewritten or len(rewritten) > MAX_LENGTH:
        logger.warning("질문 재작성 결과를 버린다: %r", content[:120])
        return message
    return rewritten
