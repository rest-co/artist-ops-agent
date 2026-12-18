# ADR-0022: Ollama를 기본으로 두고 OAuth 기반 OpenAI 호환 GPT provider를 선택 지원

- 상태: 채택
- 날짜: 확인 필요

## 배경

개발 단계에서는 로컬 Ollama를 사용해 외부 API 비용과 데이터 전송을 줄이는 방향을 우선했다. 하지만 로컬 모델의 응답 속도·추론 품질·Tool Calling 안정성이 충분하지 않은 경우가 있었고, 운영·검증 과정에서 OAuth로 인증된 GPT 계열 모델을 사용할 필요도 있었다.

애플리케이션이 OAuth 로그인이나 token 갱신을 직접 구현하면 인증 로직과 비밀정보 관리 범위가 커진다. 이미 호스트에서 OpenAI 호환 `/v1` endpoint를 제공하는 OAuth 프록시를 사용할 수 있으므로, 애플리케이션은 provider에 관계없이 동일한 chat 호출 계약을 사용하는 편이 단순하다.

## 결정

LLM provider를 환경변수로 선택할 수 있게 한다.

```text
LLM_PROVIDER=ollama
→ Ollama /api/chat

LLM_PROVIDER=openai_compatible
→ OpenAI 호환 /v1/chat/completions
```

Ollama를 기본 provider로 유지하고, 필요할 때 OpenAI 호환 endpoint를 통해 OAuth 프록시 뒤의 GPT 계열 모델을 선택한다.

애플리케이션은 OAuth 로그인·token 발급·token 갱신을 직접 처리하지 않는다. OAuth 인증과 외부 provider 연결은 로컬 프록시가 담당하고, 애플리케이션은 프록시의 OpenAI 호환 HTTP API만 호출한다.

Docker에서는 호스트 프록시에 다음 주소로 접근한다.

```text
http://host.docker.internal:10531/v1
```

호스트에서 직접 실행할 때는 다음 주소를 사용한다.

```text
http://127.0.0.1:10531/v1
```

실제 model명과 endpoint는 `.env`에서 설정하며, OAuth credential·token·API Key는 코드·문서·로그에 기록하지 않는다.

## 대안

- 모든 기능을 Ollama 로컬 모델로만 처리
- 애플리케이션이 OAuth 인증과 token 관리를 직접 구현
- 외부 OpenAI API를 애플리케이션에서 직접 호출
- provider별로 별도 서비스 코드를 구현

## 결과

로컬 Ollama를 사용하는 비용·개인정보 전송 최소화 경로를 유지하면서, 필요할 때 OAuth 프록시를 통한 GPT 계열 모델로 전환할 수 있다. Docker와 호스트 실행에서 endpoint를 분리해 `127.0.0.1` 오접속 문제도 피한다.

대신 OpenAI 호환 provider를 사용하면 프록시 뒤의 실제 공급자 정책, 사용량 제한, 유료 여부에 영향을 받는다. 현재 저장소만으로 OAuth provider의 실제 인증 성공, GPT model명, 과금 여부를 확정할 수 없으므로 운영 환경에서 별도 확인해야 한다.
