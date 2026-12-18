"""두 영역을 함께 묻는 질문이 루프로 가는지 본다.

전에는 marker 가 먼저 걸린 한 영역만 보고 반쪽 답을 냈다. `뉴스에 많이 나온
주제가 유튜브 반응도 좋았어?` 는 유튜브만 찾아보고 끝났다.
"""

import pytest

from app.routers.agent import _route
from tests.test_chat_api import build_client


@pytest.mark.parametrize(
    "question",
    [
        "뉴스에 많이 나온 주제가 유튜브 반응도 좋았어?",
        "위키에 바뀐 내용이 기사로도 나왔어?",
        "위키에 적힌 소속사가 기사에도 나와?",
    ],
)
def test_two_areas_go_to_loop(question):
    assert _route(question) == "loop"


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("유튜브 댓글 반응 어때?", "youtube"),
        ("나무위키 문서 바뀐 거 있어?", "wiki"),
        ("어제 기사 뭐 났어?", "news"),
        # marker 가 없으면 영역을 단정하지 않는다. 예전 동작 그대로다.
        ("데뷔 연도가 언제야?", "auto"),
    ],
)
def test_single_area_routing_is_unchanged(question, expected):
    assert _route(question) == expected


def test_coverage_wins_over_area_markers():
    """수집 여부를 묻는 질문은 찾는 게 아니라 세는 것이다. 영역 판정보다 앞선다."""
    assert _route("8월 19일 뉴스 수집되었어?") == "coverage"


def test_chat_endpoint_runs_the_loop_for_cross_area_question(monkeypatch):
    """화면이 쓰는 /chat 이 실제로 루프를 부르는지 본다.

    루프는 만들어져 있었지만 /loop 에만 붙어 있어서 화면에서 쓰이지 않았다.
    """
    import app.routers.agent as agent_router

    seen = {}

    def fake_loop(question, tools, _settings):
        seen["question"] = question
        seen["tools"] = sorted(tools)
        return {
            "answer": "뉴스 상위 주제와 유튜브 반응을 함께 봤습니다.",
            "sources": [{"type": "news"}, {"type": "youtube"}],
            "tool_name": "get_youtube_reaction",
            "tools_used": ["search_news", "get_youtube_reaction"],
            "steps": 3,
        }

    monkeypatch.setattr(agent_router, "run_agent_loop", fake_loop)
    client = build_client()
    response = client.post(
        "/api/agent/chat",
        json={"message": "뉴스에 많이 나온 주제가 유튜브 반응도 좋았어?"},
    )

    assert response.status_code == 200
    body = response.json()
    assert seen["question"] == "뉴스에 많이 나온 주제가 유튜브 반응도 좋았어?"
    # 루프가 네 도구를 다 고를 수 있어야 한다. 한 영역으로 묶어 주면 의미가 없다.
    assert seen["tools"] == [
        "count_news_coverage",
        "get_youtube_reaction",
        "search_news",
        "search_wiki_document",
    ]
    assert body["area"] == "loop"
    assert body["tools_used"] == ["search_news", "get_youtube_reaction"]
    assert body["steps"] == 3


def test_chat_endpoint_does_not_run_the_loop_for_single_area_question(monkeypatch):
    """한 영역으로 끝나는 질문은 규칙 경로로 간다. 매번 모델을 부르지 않는다(ADR-0003)."""
    import app.routers.agent as agent_router

    def fail_loop(*_args, **_kwargs):
        raise AssertionError("단일 영역 질문에 루프를 불렀다")

    monkeypatch.setattr(agent_router, "run_agent_loop", fail_loop)
    monkeypatch.setattr(
        agent_router,
        "_youtube",
        lambda _db, _message: {"answer": "댓글 3건", "sources": [{"type": "youtube"}]},
    )
    client = build_client()
    response = client.post("/api/agent/chat", json={"message": "유튜브 댓글 반응 어때?"})

    assert response.status_code == 200
    assert response.json()["area"] == "youtube"
