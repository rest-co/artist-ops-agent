import json

import pytest

from app.services.youtube_analysis import analyze_comment_batch


def test_comment_analysis_uses_structured_ollama_result():
    captured = {}

    def fake_chat(base_url, model, messages, *, json_format, timeout):
        captured["messages"] = messages
        captured["json_format"] = json_format
        return {
            "message": {
                "content": json.dumps(
                    {
                        "analyses": [
                            {
                                "comment_id": "item",
                                "sentiment": "positive",
                                "category": "vocal",
                                "risk_level": "none",
                                "abuse_type": "none",
                                "confidence": 0.94,
                                "keywords": ["목소리", "음색"],
                            }
                        ]
                    },
                    ensure_ascii=False,
                )
            }
        }

    results = analyze_comment_batch(
        [("youtube-opaque-comment-id", "목소리와 음색이 정말 좋아요")],
        base_url="http://ollama",
        model="qwen3:8b",
        chatter=fake_chat,
    )

    assert results[0].comment_id == "youtube-opaque-comment-id"
    assert results[0].sentiment == "positive"
    assert results[0].category == "vocal"
    assert results[0].risk_level == "none"
    assert results[0].keywords == ["목소리", "음색"]
    assert captured["json_format"] is True
    # Qwen3 지시어(`/no_think`)는 지웠다. 프록시의 GPT 모델에게는 그냥 글자였다.
    assert "/no_think" not in captured["messages"][0]["content"]
    assert "정당한 비판" in captured["messages"][0]["content"]
    assert '"comment_id": "item"' in captured["messages"][1]["content"]
    assert "youtube-opaque-comment-id" not in captured["messages"][1]["content"]


def test_comment_analysis_retries_malformed_json():
    calls = 0

    def fake_chat(base_url, model, messages, *, json_format, timeout):
        nonlocal calls
        calls += 1
        if calls == 1:
            return {"message": {"content": '{"analyses": ['}}
        return {
            "message": {
                "content": json.dumps(
                    {
                        "analyses": [
                            {
                                "comment_id": "item",
                                "sentiment": "neutral",
                                "category": "other",
                                "risk_level": "none",
                                "abuse_type": "none",
                                "confidence": 0.6,
                                "keywords": [],
                            }
                        ]
                    }
                )
            }
        }

    result = analyze_comment_batch(
        [("real-id", "일반 댓글")],
        base_url="http://ollama",
        model="qwen3:4b",
        chatter=fake_chat,
    )

    assert calls == 2
    assert result[0].comment_id == "real-id"


def test_comment_analysis_rejects_unknown_comment_id():
    def fake_chat(base_url, model, messages, *, json_format, timeout):
        return {
            "message": {
                "content": json.dumps(
                    {
                        "analyses": [
                            {
                                "comment_id": "invented-id",
                                "sentiment": "negative",
                                "category": "issue",
                                "risk_level": "high",
                                "abuse_type": "harassment",
                                "confidence": 0.9,
                                "keywords": ["논란"],
                            }
                        ]
                    }
                )
            }
        }

    with pytest.raises(RuntimeError, match="알 수 없는 comment_id"):
        analyze_comment_batch(
            [("real-id", "테스트 댓글")],
            base_url="http://ollama",
            model="qwen3:8b",
            chatter=fake_chat,
        )


def test_comment_analysis_rejects_invalid_enum():
    def fake_chat(base_url, model, messages, *, json_format, timeout):
        return {
            "message": {
                "content": json.dumps(
                    {
                        "analyses": [
                            {
                                "comment_id": "item",
                                "sentiment": "angry",
                                "category": "vocal",
                                "risk_level": "none",
                                "abuse_type": "none",
                                "confidence": 0.7,
                                "keywords": [],
                            }
                        ]
                    }
                )
            }
        }

    with pytest.raises(RuntimeError, match="허용되지 않은 sentiment"):
        analyze_comment_batch(
            [("c1", "테스트 댓글")],
            base_url="http://ollama",
            model="qwen3:8b",
            chatter=fake_chat,
        )


def test_comment_analysis_treats_criticism_as_non_abusive():
    def fake_chat(base_url, model, messages, *, json_format, timeout):
        return {
            "message": {
                "content": json.dumps(
                    {
                        "analyses": [
                            {
                                "comment_id": "item",
                                "sentiment": "negative",
                                "category": "criticism",
                                "risk_level": "none",
                                "abuse_type": "criticism",
                                "confidence": 0.8,
                                "keywords": ["편집"],
                            }
                        ]
                    }
                )
            }
        }

    result = analyze_comment_batch(
        [("c1", "이번 영상 편집은 조금 아쉬워요")],
        base_url="http://ollama",
        model="qwen3:4b",
        chatter=fake_chat,
    )

    assert result[0].category == "criticism"
    assert result[0].abuse_type == "none"


def test_comment_analysis_never_treats_criticism_as_abuse_type():
    def fake_chat(base_url, model, messages, *, json_format, timeout):
        return {
            "message": {
                "content": json.dumps(
                    {
                        "analyses": [
                            {
                                "comment_id": "item",
                                "sentiment": "negative",
                                "category": "issue",
                                "risk_level": "low",
                                "abuse_type": "criticism",
                                "confidence": 0.7,
                                "keywords": ["의견"],
                            }
                        ]
                    }
                )
            }
        }

    result = analyze_comment_batch(
        [("real-id", "일반적인 비판 의견")],
        base_url="http://ollama",
        model="qwen3:4b",
        chatter=fake_chat,
    )

    assert result[0].category == "issue"
    assert result[0].abuse_type == "none"


def test_comment_analysis_defaults_missing_risk_only_for_non_abusive_comment():
    def fake_chat(base_url, model, messages, *, json_format, timeout):
        return {
            "message": {
                "content": json.dumps(
                    {
                        "analyses": [
                            {
                                "comment_id": "item",
                                "sentiment": "neutral",
                                "category": "other",
                                "risk_level": None,
                                "abuse_type": "none",
                                "confidence": 0.6,
                                "keywords": [],
                            }
                        ]
                    }
                )
            }
        }

    result = analyze_comment_batch(
        [("real-id", "일반 댓글")],
        base_url="http://ollama",
        model="qwen3:4b",
        chatter=fake_chat,
    )

    assert result[0].risk_level == "none"


def test_comment_analysis_defaults_missing_abuse_only_for_no_risk_comment():
    def fake_chat(base_url, model, messages, *, json_format, timeout):
        return {
            "message": {
                "content": json.dumps(
                    {
                        "analyses": [
                            {
                                "comment_id": "item",
                                "sentiment": "positive",
                                "category": "support",
                                "risk_level": "none",
                                "abuse_type": None,
                                "confidence": 0.7,
                                "keywords": ["응원"],
                            }
                        ]
                    }
                )
            }
        }

    result = analyze_comment_batch(
        [("real-id", "응원합니다")],
        base_url="http://ollama",
        model="qwen3:4b",
        chatter=fake_chat,
    )

    assert result[0].abuse_type == "none"


def test_comment_analysis_keeps_only_attacks_on_the_artist():
    """프롬프트에서 뺀 유형을 모델이 내놓아도 저장되지 않는다(ADR-0036)."""

    def fake_chat(base_url, model, messages, *, json_format, timeout):
        return {
            "message": {
                "content": json.dumps(
                    {
                        "analyses": [
                            {
                                "comment_id": "item_1",
                                "sentiment": "neutral",
                                "category": "spam",
                                "risk_level": "low",
                                "abuse_type": "spam",
                                "confidence": 0.8,
                                "keywords": ["맞구독"],
                            },
                            {
                                "comment_id": "item_2",
                                "sentiment": "negative",
                                "category": "issue",
                                "risk_level": "medium",
                                "abuse_type": "misinformation_suspected",
                                "confidence": 0.6,
                                "keywords": ["소문"],
                            },
                            {
                                "comment_id": "item_3",
                                "sentiment": "negative",
                                "category": "appearance",
                                "risk_level": "medium",
                                "abuse_type": "insult",
                                "confidence": 0.8,
                                "keywords": ["외모"],
                            },
                        ]
                    }
                )
            }
        }

    result = analyze_comment_batch(
        [("c1", "맞구독 갑니다"), ("c2", "그런 소문 들었어요"), ("c3", "왜 이렇게 늙어 보이냐")],
        base_url="http://ollama",
        model="qwen3:4b",
        chatter=fake_chat,
    )

    assert [a.abuse_type for a in result] == ["none", "none", "insult"]
