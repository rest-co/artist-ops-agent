import json
import logging
import time

import httpx

logger = logging.getLogger(__name__)


SYSTEM_PROMPT = """당신은 아티스트 콘텐츠 운영 보조자입니다.
나무위키 문서의 변경사항만 보고 중요도를 판단하세요.
반드시 JSON 객체만 반환하세요.
필드:
- importance: high, medium, low 중 하나
- category: schedule, release, activity, profile, controversy, correction, other 중 하나
- summary: 변경사항의 한국어 요약
- reason: 중요도 판단 이유
- needs_review: boolean
- review_items: 확인해야 할 구체적인 한국어 문장 배열
공식 출처로 검증되지 않은 위키 내용은 사실로 단정하지 마세요."""


def _fallback(changes: list[dict], status: str) -> dict:
    labels = {"added": "추가", "modified": "수정", "deleted": "삭제"}
    summary = ", ".join(
        f"'{item['section']}' {labels[item['change_type']]}" for item in changes[:5]
    )
    if len(changes) > 5:
        summary += f" 외 {len(changes) - 5}건"
    return {
        "importance": "unknown",
        "category": "other",
        "summary": summary or "변경사항이 있습니다.",
        "reason": "로컬 LLM 분석을 완료하지 못해 규칙 기반 요약만 생성했습니다.",
        "needs_review": True,
        "review_items": ["변경된 내용이 공식 자료와 일치하는지 확인"],
        "llm_status": status,
    }


RETRYABLE_ATTEMPTS = 3
RETRY_WAIT_SECONDS = 5

# 연결과 생성을 나눠서 본다. 프록시가 죽었으면 연결이 5초 안에 거절되고, 모델이
# 오래 생각하는 것은 read 로 기다린다. 하나로 두면 "프록시 없음"도 timeout 만큼
# 기다린 뒤에야 드러난다(2026-10-25에 그래서 수집이 길게 실패했다).
CONNECT_TIMEOUT_SECONDS = 5.0
WRITE_TIMEOUT_SECONDS = 10.0


def request_timeout(read_seconds: float) -> httpx.Timeout:
    return httpx.Timeout(
        connect=CONNECT_TIMEOUT_SECONDS,
        read=float(read_seconds),
        write=WRITE_TIMEOUT_SECONDS,
        pool=CONNECT_TIMEOUT_SECONDS,
    )


def _is_transient(exc: Exception) -> bool:
    """다시 걸면 될 만한 실패인가.

    OAuth 프록시는 상위 서비스로 중계하므로 그쪽이 잠깐 흔들리면 500을 그대로
    내려준다. 요청 자체가 잘못된 4xx는 다시 걸어도 같은 답이므로 제외한다.
    """
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code >= 500 or exc.response.status_code == 429
    return isinstance(exc, (httpx.TimeoutException, httpx.TransportError))


def retry_transient(operation, *, what: str):
    """일시적 실패면 다시 건다.

    호출부는 원래 예외를 `raise ... from exc` 로 달아 던져야 한다. 그 원인을 보고
    다시 걸어도 될 실패인지 판단한다.
    """
    last: Exception | None = None
    for attempt in range(RETRYABLE_ATTEMPTS):
        try:
            return operation()
        except Exception as exc:
            cause = exc.__cause__
            if not (isinstance(cause, Exception) and _is_transient(cause)):
                raise
            last = exc
            if attempt < RETRYABLE_ATTEMPTS - 1:
                logger.warning(
                    "%s 실패, %s초 뒤 재시도 (%s/%s): %s",
                    what, RETRY_WAIT_SECONDS, attempt + 1, RETRYABLE_ATTEMPTS, exc,
                )
                time.sleep(RETRY_WAIT_SECONDS)
    raise last


def chat(
    base_url: str,
    model: str,
    messages: list[dict],
    *,
    tools: list[dict] | None = None,
    json_format: bool = False,
    timeout: int = 120,
    provider: str = "ollama",
) -> dict:
    if provider == "openai_compatible":
        return retry_transient(
            lambda: _openai_compatible_chat(
                base_url,
                model,
                messages,
                tools=tools,
                json_format=json_format,
                timeout=timeout,
            ),
            what="LLM 호출",
        )
    if provider != "ollama":
        raise ValueError(f"지원하지 않는 LLM provider: {provider}")

    payload: dict = {
        "model": model,
        "stream": False,
        "think": False,
        "messages": messages,
    }
    if tools:
        payload["tools"] = tools
    if json_format:
        payload["format"] = "json"
    def call() -> dict:
        try:
            response = httpx.post(
                f"{base_url.rstrip('/')}/api/chat",
                json=payload,
                timeout=request_timeout(timeout),
            )
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            raise RuntimeError(f"Ollama 채팅 호출 실패: {exc}") from exc

    return retry_transient(call, what="Ollama 채팅 호출")


def _openai_compatible_chat(
    base_url: str,
    model: str,
    messages: list[dict],
    *,
    tools: list[dict] | None,
    json_format: bool,
    timeout: int,
) -> dict:
    payload: dict = {"model": model, "messages": messages, "stream": False}
    if tools:
        payload["tools"] = tools
    if json_format:
        payload["response_format"] = {"type": "json_object"}
    try:
        response = httpx.post(
            f"{base_url.rstrip('/')}/chat/completions",
            json=payload,
            timeout=request_timeout(timeout),
        )
        response.raise_for_status()
        raw_message = response.json()["choices"][0]["message"]
        return {
            "message": {
                "content": raw_message.get("content") or "",
                "tool_calls": raw_message.get("tool_calls") or [],
            }
        }
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
        raise RuntimeError(f"OpenAI 호환 LLM 채팅 호출 실패: {exc}") from exc


def analyze_changes(
    changes: list[dict],
    base_url: str,
    model: str,
    timeout: int = 120,
    provider: str = "ollama",
) -> dict:
    compact = []
    for item in changes:
        compact.append(
            {
                "section": item["section"],
                "change_type": item["change_type"],
                "before": (item.get("before") or "")[:3000],
                "after": (item.get("after") or "")[:3000],
            }
        )
    try:
        payload = chat(
            base_url,
            model,
            [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(compact, ensure_ascii=False)},
            ],
            json_format=True,
            timeout=timeout,
            provider=provider,
        )
        result = json.loads(payload["message"]["content"])
        result["llm_status"] = "completed"
        return result
    except (RuntimeError, httpx.HTTPError, KeyError, ValueError, TypeError):
        return _fallback(changes, "unavailable")

