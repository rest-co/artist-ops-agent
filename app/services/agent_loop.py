"""도구 결과를 다시 모델에 넣어 다음 행동을 정하는 루프.

기존 경로(`routers/agent.py`의 `_route`)는 영역을 한 번 정하고 함수를 한 번
부르고 끝난다. 그래서 "뉴스에 많이 나온 주제가 유튜브 반응도 좋았어?"처럼 두
영역을 엮는 질문에 한쪽만 보고 답한다.

이 루프는 그 질문만 받는다. 규칙으로 바로 처리되는 질문은 기존 경로가 계속
맡는다(ADR-0003). 매일 도는 수집 경로는 건드리지 않는다. 프록시가 자주 죽는
환경이라 운영 경로에 다단계 판단을 얹지 않는다.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable

from app.config import Settings
from app.services.ollama import chat

logger = logging.getLogger(__name__)

# 같은 자리를 맴도는 것이 루프의 가장 흔한 실패다. 반복과 중복 호출을 막는다.
MAX_STEPS = 4

SYSTEM_PROMPT_TEMPLATE = """당신은 {keyword} 운영 보조 에이전트입니다.
이 시스템이 다루는 대상은 항상 {keyword}입니다. 질문에 이름이 없어도 {keyword}를
뜻합니다.

쓸 수 있는 도구:
{tools}

매번 JSON 객체 하나만 반환하세요. 두 가지 중 하나입니다.

도구를 부를 때:   {{"action": "도구이름", "query": "찾을 내용"}}
답할 때:          {{"answer": "한국어 답변"}}

규칙:
- 되묻지 마세요. 모호하면 먼저 도구로 찾아보세요.
- 도구가 돌려준 근거만 사용하세요. 없으면 없다고 답하세요.
- 두 영역을 비교하는 질문이면 도구를 하나씩 따로 부른 뒤 합쳐서 답하세요.
- 근거를 모았으면 더 부르지 말고 answer 로 끝내세요.
- 같은 도구를 같은 query 로 다시 부르지 마세요."""


TOOL_DESCRIPTIONS = {
    "search_news": "저장된 뉴스 기사에서 찾는다. 보도 내용, 기사 주제에 쓴다.",
    "get_youtube_reaction": "활성 영상의 댓글 반응과 감성 분포를 가져온다.",
    "search_wiki_document": "저장된 나무위키 문서 내용을 찾는다. 인물 정보에 쓴다.",
    "count_news_coverage": "기간별 수집 건수를 센다. 수집 여부 질문에 쓴다.",
}


def _first_json_object(raw: str) -> dict | None:
    """응답에서 JSON 객체 하나만 읽는다.

    모델이 다음 단계까지 미리 적어 JSON을 여러 개 이어 붙여 보내는 일이 있다
    (2026-10-30, gpt-5.6-luna). 그때 전체를 파싱하면 실패하므로 첫 객체만 쓰고
    나머지는 버린다. 한 단계가 끝나면 도구 결과를 보고 다시 판단해야 한다.
    """
    text = raw.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        text = fenced.group(1).strip()
    try:
        value, _ = json.JSONDecoder().raw_decode(text)
    except (json.JSONDecodeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def run_agent_loop(
    message: str,
    tools: dict[str, Callable[[str], dict]],
    settings: Settings,
    *,
    chat_client=chat,
    max_steps: int = MAX_STEPS,
) -> dict[str, Any]:
    """도구를 여러 번 부를 수 있게 모델과 주고받는다.

    `tools`는 이름 -> 호출 가능 객체다. 호출부가 DB 세션을 묶어 넘긴다. 이
    모듈은 DB를 모른다.
    """
    provider, base_url, model = settings.generation_endpoint(settings.ollama_model)
    listing = chr(10).join(f"- {name}: {TOOL_DESCRIPTIONS[name]}" for name in tools)
    history: list[dict] = [
        {
            "role": "system",
            "content": SYSTEM_PROMPT_TEMPLATE.format(keyword=settings.news_keyword, tools=listing),
        },
        {"role": "user", "content": message},
    ]
    used: list[str] = []
    sources: list[dict] = []
    called: set[tuple[str, str]] = set()

    def done(answer: str, steps: int, **extra) -> dict[str, Any]:
        return {
            "answer": answer,
            "sources": sources,
            "tool_name": used[-1] if used else None,
            "tools_used": used,
            "steps": steps,
            **extra,
        }

    for step in range(max_steps):
        options = {"json_format": True}
        if provider != "ollama":
            options["provider"] = provider
        payload = chat_client(base_url, model, history, **options)
        raw = (payload.get("message", {}).get("content") or "").strip()
        decision = _first_json_object(raw)
        if decision is None:
            # JSON 강제를 따르지 않으면 그 텍스트를 답으로 받는다.
            return done(raw or "근거를 찾지 못했습니다.", step + 1)
        if decision.get("answer"):
            return done(str(decision["answer"]).strip(), step + 1)

        name = decision.get("action")
        query = str(decision.get("query") or message)
        history.append({"role": "assistant", "content": raw})

        if name not in tools:
            history.append({"role": "user", "content": f"'{name}'는 없는 도구입니다. 목록에서 고르세요."})
            continue
        if (name, query) in called:
            history.append({"role": "user", "content": "이미 같은 query 로 불렀습니다. 모은 근거로 answer 를 주세요."})
            continue

        called.add((name, query))
        try:
            result = tools[name](query)
        except Exception as exc:
            logger.warning("도구 %s 실패: %s", name, exc)
            history.append({"role": "user", "content": f"{name} 실행이 실패했습니다: {exc}"})
            continue

        used.append(name)
        sources.extend(result.get("sources") or [])
        observation = json.dumps(
            {"tool": name, "answer": result.get("answer"), "articles": (result.get("articles") or [])[:5]},
            ensure_ascii=False,
        )[:4000]
        history.append({"role": "user", "content": "도구 결과:" + chr(10) + observation})

    logger.info("루프가 %s단계를 다 썼습니다 (사용한 도구: %s)", max_steps, used)
    return done("여러 번 찾아봤지만 질문에 답할 근거를 충분히 모으지 못했습니다.", max_steps, exhausted=True)
