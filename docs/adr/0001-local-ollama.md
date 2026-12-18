# ADR-0001: 로컬 Ollama를 기본 LLM provider로 사용

- 상태: 채택
- 날짜: 2026-08-02

## 배경

문서 수집·RAG·Agent 실험을 반복하면서 외부 API 비용과 데이터 전송을 최소화해야 했다.

## 결정

생성·Tool Calling은 기본적으로 `qwen3:4b`, 임베딩은 `qwen3-embedding:0.6b`를 Ollama로 실행한다. API는 기본적으로 `127.0.0.1:11434`를 사용한다.

이 결정은 다른 provider를 영구적으로 금지한다는 뜻이 아니다. 품질·속도·Tool Calling 검증이 필요한 경우 OpenAI 호환 provider를 선택할 수 있으며, OAuth 프록시를 통한 GPT 사용 결정은 [ADR-0022](0022-ollama-and-oauth-openai-compatible-provider.md)에 기록한다.

## 대안

- OpenAI·Anthropic 등 외부 API
- 더 큰 로컬 생성 모델
- 임베딩 전용 외부 서비스

## 결과

장점은 기본 경로에서 비용 없음, 데이터 로컬 유지, 오프라인 실험 가능성이다. 단점은 CPU 환경에서 답변 latency가 길고 작은 모델의 Tool 선택·JSON 준수율이 제한적이라는 점이다. 따라서 결정적 라우팅과 응답 검증이 필요하다. 외부 provider를 선택하면 비용·데이터 전송·provider 정책은 별도로 적용된다.
