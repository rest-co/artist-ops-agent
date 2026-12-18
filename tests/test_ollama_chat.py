from app.services import ollama
from app.config import Settings


class FakeResponse:
    def raise_for_status(self):
        return None

    def json(self):
        return {"message": {"content": "ok"}}


def test_chat_disables_qwen_thinking_by_default(monkeypatch):
    captured = {}

    def fake_post(url, json, timeout):
        captured["url"] = url
        captured["json"] = json
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(ollama.httpx, "post", fake_post)

    result = ollama.chat(
        "http://127.0.0.1:11434",
        "qwen3:4b",
        [{"role": "user", "content": "안녕"}],
    )

    assert result["message"]["content"] == "ok"
    assert captured["json"]["think"] is False


def test_chat_normalizes_openai_compatible_response(monkeypatch):
    captured = {}

    class OpenAICompatibleResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "choices": [
                    {
                        "message": {
                            "content": '{"ok":true}',
                            "tool_calls": [
                                {
                                    "type": "function",
                                    "function": {
                                        "name": "search_documents",
                                        "arguments": '{"query":"A아티스트"}',
                                    },
                                }
                            ],
                        }
                    }
                ]
            }

    def fake_post(url, json, timeout):
        captured["url"] = url
        captured["json"] = json
        captured["timeout"] = timeout
        return OpenAICompatibleResponse()

    monkeypatch.setattr(ollama.httpx, "post", fake_post)

    result = ollama.chat(
        "http://127.0.0.1:10531/v1",
        "available-model-id",
        [{"role": "user", "content": "안녕"}],
        provider="openai_compatible",
        tools=[{"type": "function", "function": {"name": "search_documents"}}],
        json_format=True,
    )

    assert captured["url"] == "http://127.0.0.1:10531/v1/chat/completions"
    assert captured["json"]["response_format"] == {"type": "json_object"}
    assert result["message"]["content"] == '{"ok":true}'
    assert result["message"]["tool_calls"][0]["function"]["name"] == "search_documents"


def test_openai_compatible_provider_requires_a_model_id():
    settings = Settings(
        llm_provider="openai_compatible",
        openai_compatible_model=None,
    )

    try:
        settings.generation_endpoint("qwen3:4b")
    except ValueError as exc:
        assert "OPENAI_COMPATIBLE_MODEL" in str(exc)
    else:
        raise AssertionError("OpenAI 호환 모델 ID 없이 provider를 선택하면 안 됩니다.")


def test_openai_compatible_provider_selects_its_own_endpoint_and_model():
    settings = Settings(
        llm_provider="openai_compatible",
        openai_compatible_base_url="http://127.0.0.1:10531/v1",
        openai_compatible_model="available-model-id",
    )

    assert settings.generation_endpoint("qwen3:4b") == (
        "openai_compatible",
        "http://127.0.0.1:10531/v1",
        "available-model-id",
    )
