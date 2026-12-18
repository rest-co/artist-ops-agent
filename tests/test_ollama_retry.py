import httpx
import pytest

from app.services import ollama


def _http_error(status: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "http://proxy/v1/chat/completions")
    response = httpx.Response(status, request=request)
    return httpx.HTTPStatusError("boom", request=request, response=response)


def _wrapped(exc: Exception) -> RuntimeError:
    error = RuntimeError("OpenAI 호환 LLM 채팅 호출 실패")
    error.__cause__ = exc
    return error


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(ollama.time, "sleep", lambda _: None)


def test_retries_on_500_and_returns_success(monkeypatch):
    calls = []

    def fake(*args, **kwargs):
        calls.append(1)
        if len(calls) < 3:
            raise _wrapped(_http_error(500))
        return {"message": {"content": "ok", "tool_calls": []}}

    monkeypatch.setattr(ollama, "_openai_compatible_chat", fake)
    result = ollama.chat("http://proxy/v1", "m", [], provider="openai_compatible")

    assert result["message"]["content"] == "ok"
    assert len(calls) == 3


def test_gives_up_after_max_attempts(monkeypatch):
    calls = []

    def fake(*args, **kwargs):
        calls.append(1)
        raise _wrapped(_http_error(503))

    monkeypatch.setattr(ollama, "_openai_compatible_chat", fake)
    with pytest.raises(RuntimeError):
        ollama.chat("http://proxy/v1", "m", [], provider="openai_compatible")

    assert len(calls) == ollama.RETRYABLE_ATTEMPTS


def test_does_not_retry_client_error(monkeypatch):
    """400은 다시 걸어도 같은 답이다."""
    calls = []

    def fake(*args, **kwargs):
        calls.append(1)
        raise _wrapped(_http_error(400))

    monkeypatch.setattr(ollama, "_openai_compatible_chat", fake)
    with pytest.raises(RuntimeError):
        ollama.chat("http://proxy/v1", "m", [], provider="openai_compatible")

    assert len(calls) == 1


def test_retries_on_timeout(monkeypatch):
    calls = []

    def fake(*args, **kwargs):
        calls.append(1)
        if len(calls) < 2:
            raise _wrapped(httpx.ReadTimeout("timed out"))
        return {"message": {"content": "ok", "tool_calls": []}}

    monkeypatch.setattr(ollama, "_openai_compatible_chat", fake)
    ollama.chat("http://proxy/v1", "m", [], provider="openai_compatible")

    assert len(calls) == 2


def _connect_error() -> httpx.ConnectError:
    return httpx.ConnectError("Connection refused")


def test_ollama_chat_retries_transient_failures(monkeypatch):
    """Ollama 경로에는 재시도가 없었다. 색인·요약이 한 번 흔들리면 그대로 실패했다."""
    calls = []

    def fake_post(url, json, timeout):
        calls.append(timeout)
        if len(calls) < 3:
            raise _connect_error()
        return httpx.Response(
            200,
            json={"message": {"content": "ok"}},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(ollama.httpx, "post", fake_post)
    result = ollama.chat("http://ollama", "qwen3:4b", [], provider="ollama")

    assert result["message"]["content"] == "ok"
    assert len(calls) == 3


def test_request_timeout_separates_connect_from_read():
    """프록시가 죽었는지는 5초면 안다. 모델이 오래 생각하는 것과 구분한다."""
    timeout = ollama.request_timeout(300)

    assert timeout.connect == 5.0
    assert timeout.read == 300.0
    assert timeout.write == 10.0


def test_ollama_chat_does_not_retry_a_bad_request(monkeypatch):
    calls = []

    def fake_post(url, json, timeout):
        calls.append(1)
        request = httpx.Request("POST", url)
        raise httpx.HTTPStatusError(
            "bad", request=request, response=httpx.Response(400, request=request)
        )

    monkeypatch.setattr(ollama.httpx, "post", fake_post)
    with pytest.raises(RuntimeError):
        ollama.chat("http://ollama", "qwen3:4b", [], provider="ollama")

    assert len(calls) == 1
