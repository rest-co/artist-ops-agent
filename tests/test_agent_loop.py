"""루프가 여러 도구를 거쳐 답하고, 맴돌지 않고 끝나는지 본다."""

from types import SimpleNamespace

from app.services.agent_loop import run_agent_loop


def _settings():
    return SimpleNamespace(
        ollama_model="qwen3:4b",
        news_keyword="A아티스트",
        generation_endpoint=lambda model: ("ollama", "http://ollama", model),
    )


import json


def _action(name, query):
    return {"message": {"content": json.dumps({"action": name, "query": query}, ensure_ascii=False)}}


def _answer(text):
    return {"message": {"content": json.dumps({"answer": text}, ensure_ascii=False)}}


def test_loop_calls_two_areas_then_answers():
    """두 영역을 엮는 질문은 도구를 두 번 부른 뒤 답해야 한다."""
    replies = [
        _action("search_news", "최근 주제"),
        _action("get_youtube_reaction", "반응"),
        _answer("뉴스 주제는 신곡이고 유튜브 반응도 긍정이 많습니다."),
    ]
    seen = []

    def chat_client(base_url, model, messages, **kwargs):
        assert kwargs["json_format"] is True, "JSON 강제로 불러야 한다"
        return replies[min(len(seen), len(replies) - 1)]

    tools = {
        "search_news": lambda q: (seen.append("news"), {"answer": "신곡 기사 5건", "sources": [{"title": "신곡"}]})[1],
        "get_youtube_reaction": lambda q: (seen.append("yt"), {"answer": "긍정 70%", "sources": []})[1],
    }

    result = run_agent_loop("뉴스 주제가 유튜브 반응도 좋았어?", tools, _settings(), chat_client=chat_client)

    assert result["tools_used"] == ["search_news", "get_youtube_reaction"]
    assert "신곡" in result["answer"]
    assert result["sources"] == [{"title": "신곡"}]
    assert result["steps"] == 3


def test_loop_stops_repeating_the_same_call():
    """같은 도구를 같은 인자로 계속 부르면 맴돈다. 한 번만 실행해야 한다."""
    runs = []

    def chat_client(base_url, model, messages, **kwargs):
        return _action("search_news", "같은 질문")

    tools = {"search_news": lambda q: (runs.append(q), {"answer": "결과"})[1]}
    result = run_agent_loop("같은 질문", tools, _settings(), chat_client=chat_client, max_steps=4)

    assert len(runs) == 1
    assert result["exhausted"] is True


def test_loop_keeps_going_when_a_tool_raises():
    """도구 하나가 실패해도 루프는 다음 판단으로 넘어간다."""
    replies = [
        _action("search_news", "질문"),
        _answer("뉴스 검색이 실패해 답할 근거가 없습니다."),
    ]
    step = {"n": 0}

    def chat_client(base_url, model, messages, **kwargs):
        reply = replies[min(step["n"], len(replies) - 1)]
        step["n"] += 1
        return reply

    def boom(_query):
        raise RuntimeError("프록시 죽음")

    result = run_agent_loop("질문", {"search_news": boom}, _settings(), chat_client=chat_client)

    assert result["tools_used"] == []
    assert "근거가 없습니다" in result["answer"]


def test_loop_answers_without_tools_when_not_needed():
    def chat_client(base_url, model, messages, **kwargs):
        return _answer("안녕하세요.")

    result = run_agent_loop("안녕", {"search_news": lambda q: {}}, _settings(), chat_client=chat_client)

    assert result["answer"] == "안녕하세요."
    assert result["steps"] == 1


def test_loop_reads_only_the_first_json_object():
    """모델이 다음 단계까지 미리 적어 JSON을 여러 개 붙여 보내는 일이 있다."""
    ran = []
    planned = (
        '{"action":"search_news","query":"주제"}' + chr(10)
        + '{"action":"get_youtube_reaction","query":"반응"}' + chr(10)
        + '{"answer":"미리 적은 답"}'
    )
    replies = [{"message": {"content": planned}}, _answer("실제 답")]
    step = {"n": 0}

    def chat_client(base_url, model, messages, **kwargs):
        reply = replies[min(step["n"], len(replies) - 1)]
        step["n"] += 1
        return reply

    tools = {"search_news": lambda q: (ran.append(q), {"answer": "기사 3건"})[1]}
    result = run_agent_loop("질문", tools, _settings(), chat_client=chat_client)

    assert ran == ["주제"], "첫 객체만 실행해야 한다"
    assert result["answer"] == "실제 답"
