# ADR-0013: Docker에서는 호스트 Ollama endpoint를 사용

- 상태: 채택
- 날짜: 확인 필요

## 배경

개발 PC에서는 애플리케이션이 `127.0.0.1:11434`의 Ollama를 직접 사용할 수 있지만, Docker 컨테이너 안의 `127.0.0.1`은 호스트가 아니라 해당 컨테이너 자신을 가리킨다.

Ollama를 별도 컨테이너로 추가하면 모델 저장소와 GPU·운영 구성이 복잡해진다.

## 결정

Docker Compose에서는 `host.docker.internal`을 사용해 운영 PC의 Ollama에 연결한다.

```text
Docker 내부: http://host.docker.internal:11434
호스트 직접 실행: http://127.0.0.1:11434
```

OpenAI 호환 endpoint도 Docker용 주소를 별도 환경변수로 제공한다.

## 대안

- 컨테이너에서 `127.0.0.1` 사용
- Ollama를 별도 Docker 컨테이너로 실행
- 외부 유료 LLM endpoint 사용

## 결과

현재 Docker 구성에서 호스트 Ollama와 로컬 모델을 재사용할 수 있다. 운영 PC의 Ollama가 실행 중이어야 하며, `host.docker.internal` 접근과 GPU·모델 설치 상태는 운영 환경에서 확인해야 한다.
