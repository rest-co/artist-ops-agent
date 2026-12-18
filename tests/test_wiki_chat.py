import json

import pytest

from app.services.wiki_chat import generate_grounded_answer


def test_grounded_answer_returns_not_found_without_sources():
    called = False

    def fake_chat(*_args, **_kwargs):
        nonlocal called
        called = True
        return {}

    result = generate_grounded_answer(
        "군 복무 내용 있어?", [], "http://ollama", "qwen3:4b", chat_client=fake_chat
    )

    assert called is False
    assert result["found"] is False
    assert result["answer"] == "현재 저장된 문서에서는 해당 내용을 찾지 못했습니다."
    assert result["sources"] == []


def test_grounded_answer_keeps_only_cited_source_indexes():
    sources = [
        {
            "section": "군 복무",
            "content": "군에 입대하여 복무하였다.",
            "snapshot_id": 3,
            "collected_at": "2026-07-31T08:59:56+00:00",
            "score": 0.91,
        },
        {
            "section": "학력",
            "content": "휘문중학교를 졸업했다.",
            "snapshot_id": 3,
            "collected_at": "2026-07-31T08:59:56+00:00",
            "score": 0.35,
        },
    ]

    def fake_chat(_base_url, _model, messages, **_kwargs):
        assert "[1] 군 복무" in messages[-1]["content"]
        assert "검색 결과에 답이 명시되어 있으면 found=true" in messages[0]["content"]
        return {
            "message": {
                "content": json.dumps(
                    {
                        "found": True,
                        "answer": "네, 군 복무 내용이 있습니다.",
                        "source_indexes": [1],
                    },
                    ensure_ascii=False,
                )
            }
        }

    result = generate_grounded_answer(
        "군 복무 내용 있어?",
        sources,
        "http://ollama",
        "qwen3:4b",
        chat_client=fake_chat,
    )

    assert result["found"] is True
    assert result["answer"] == "네, 군 복무 내용이 있습니다."
    assert result["sources"] == [sources[0]]


def test_grounded_answer_overrides_model_when_evidence_is_insufficient():
    def fake_chat(*_args, **_kwargs):
        return {
            "message": {
                "content": json.dumps(
                    {"found": False, "answer": "없습니다.", "source_indexes": []}
                )
            }
        }

    result = generate_grounded_answer(
        "콘서트 일정 알려줘",
        [
            {
                "section": "학력",
                "content": "대학교 학력 정보다.",
                "snapshot_id": 1,
                "collected_at": "2026-07-31T00:00:00+00:00",
                "score": 0.2,
            }
        ],
        "http://ollama",
        "qwen3:4b",
        chat_client=fake_chat,
    )

    assert result["found"] is False
    assert result["answer"] == "현재 저장된 문서에서는 해당 내용을 찾지 못했습니다."
    assert result["sources"] == []


def test_grounded_answer_does_not_report_timeout_as_missing_evidence():
    def failing_chat(*_args, **_kwargs):
        raise RuntimeError("Ollama 채팅 호출 실패: timed out")

    with pytest.raises(RuntimeError, match="timed out"):
        generate_grounded_answer(
            "군 복무 내용 있어?",
            [
                {
                    "section": "군 복무",
                    "content": "군에서 복무했다.",
                    "snapshot_id": 1,
                    "collected_at": "2026-07-31T00:00:00+00:00",
                    "score": 0.9,
                }
            ],
            "http://ollama",
            "qwen3:4b",
            chat_client=failing_chat,
        )
