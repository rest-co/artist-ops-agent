# 코드 학습 가이드

## 목적

이 문서의 목표는 코드를 읽은 것에서 끝나지 않고, 주요 기능을 설명하고 테스트하며 다시 구현할 수 있는 상태가 되는 것이다.

## 1. 읽는 순서

### 1단계: 문제와 경계

1. `docs/requirements.md`
2. `docs/architecture.md`
3. `docs/agent-and-rag-flow.md`
4. `docs/adr/`

먼저 코드 없이 다음을 설명한다.

- 왜 링크 깊이가 1인가?
- 왜 하위 문서를 별도 저장하는가?
- 왜 근거 없음과 timeout을 구분하는가?
- 왜 모든 Tool 선택을 LLM에 맡기지 않는가?

### 2단계: 순수 함수

1. `app/services/wiki_diff.py`
2. `app/services/wiki_rag.py::cosine_similarity`
3. `keyword_similarity`
4. `hybrid_search`
5. `build_chunks`

DB와 네트워크가 없어 가장 먼저 직접 다시 구현하기 좋다.

### 3단계: 수집과 영속성

1. `app/services/wiki_scraper.py`
2. `app/models.py`
3. `app/services/wiki_service.py`
4. `docs/data-model.md`

HTML 입력이 문단, 링크, 스냅샷, 변경으로 변환되는 과정을 추적한다.

### 4단계: RAG

1. `wiki_rag.index_snapshot`
2. `wiki_rag.search_document`
3. `wiki_chat.generate_grounded_answer`
4. 관련 테스트

검색과 생성을 분리해서 이해한다. 검색 결과가 틀린 문제와 모델 답변이 틀린 문제는 해결 방법이 다르다.

### 5단계: Agent와 API

1. `wiki_agent._route_explicit_intent`
2. `wiki_agent.select_tool`
3. `wiki_agent.run_agent_chat`
4. `routers/agent.py`
5. `routers/wiki.py`
6. `static/app.js`

한 질문이 브라우저에서 DB까지 갔다가 다시 화면으로 오는 전체 흐름을 설명한다.

## 2. 직접 재구현할 미니 과제

기존 구현을 보지 않고 별도 연습 파일이나 테스트에서 작성한 뒤 비교한다.

1. 두 벡터의 코사인 유사도
2. 질문 토큰 기반 키워드 점수
3. 문단을 최대 700자로 나누는 청커
4. 두 문서의 문단별 added/modified/deleted 비교
5. 상세 문맥의 동일 도메인 링크만 추출
6. SQLAlchemy로 문서와 스냅샷 1:N 저장
7. FastAPI 질문 API와 Pydantic schema
8. source 번호를 검증하는 근거 답변 함수
9. 명시적 의도 Tool router
10. timeout과 근거 없음 분리 테스트

## 3. 기능별 자기 점검 질문

### 수집

- HTML 구조가 바뀌면 어느 테스트가 먼저 실패해야 하는가?
- 일반 링크와 상세 링크를 어떻게 구분하는가?
- 자기 참조와 중복 URL은 어디서 차단되는가?
- 왜 자식 문서 확인에서 링크 동기화를 중단하는가?

### DB

- 최초 스냅샷과 변경 스냅샷의 차이는 무엇인가?
- 동일 해시인데 `last_checked_at`은 왜 갱신하는가?
- `WikiChange`가 두 스냅샷을 참조하는 이유는 무엇인가?
- `create_all`로 해결되지 않는 스키마 변경은 무엇인가?

### RAG

- 청크와 스냅샷을 함께 저장하는 이유는 무엇인가?
- 키워드 검색을 벡터 검색과 결합한 이유는 무엇인가?
- 질문 임베딩은 언제 생성되는가?
- 하위 문서를 명시하면 검색 범위가 어떻게 바뀌는가?
- 낮은 점수의 검색 결과가 있으면 현재 시스템은 어떻게 하는가?

### Agent

- 규칙 라우팅과 Function Calling의 역할 차이는 무엇인가?
- 모델이 다른 document_id를 반환하면 어떻게 되는가?
- `check_wiki_changes`가 읽기 전용 Tool이 아닌 이유는 무엇인가?
- Tool 선택 오류와 RAG 검색 오류를 어떻게 분리해 조사하는가?

### 실패 처리

- 근거 없음, 미색인, timeout의 사용자 의미는 각각 무엇인가?
- 변경 분석 실패는 왜 fallback하고 RAG chat timeout은 왜 전파하는가?
- 현재 JSON 형식 오류 처리에는 어떤 의미 손실이 있는가?

## 4. AI 사용 규칙

### 현재까지

```text
AI 구현 → 사용자 확인
```

### 목표 흐름

```text
사용자 요구사항 작성
→ 사용자 실패 테스트 작성
→ 사용자 최소 구현
→ AI 코드 리뷰
→ 사용자 수정
→ 사용자 회고 작성
```

실제 전환 방법:

1. 새 기능을 요청하기 전에 네가 인수 조건을 먼저 쓴다.
2. AI에게 구현 대신 테스트 리뷰를 먼저 요청한다.
3. 최소 한 함수는 직접 구현한다.
4. AI에게 정답 코드를 요청하기 전에 오류 원인 가설을 세 개 적는다.
5. 완료 후 ADR 또는 문제 해결 기록을 네 말로 수정한다.

## 5. 4주 학습 계획

### 1주차: Python·테스트

- diff, similarity, chunking을 직접 구현
- 각 함수의 경계값 테스트 작성
- `pytest -k`로 특정 테스트 실행

완료 기준: 순수 함수 5개를 코드 없이 설명하고 다시 구현할 수 있다.

### 2주차: FastAPI·SQLAlchemy

- schema → router → service → model 흐름 추적
- 임시 SQLite 테스트 작성
- 문서 등록·스냅샷 조회 API 하나 직접 구현

완료 기준: request lifecycle과 transaction 경계를 설명할 수 있다.

### 3주차: RAG·Ollama

- 청크 색인과 검색 흐름 재구현
- 질문 5개 Retrieval Hit@5 측정
- timeout과 형식 오류를 재현

완료 기준: 검색 실패와 생성 실패를 분리해서 디버깅할 수 있다.

### 4주차: Agent·운영

- Tool schema와 라우팅 테스트 작성
- 스케줄러 실패 로그 개선안을 설계
- Alembic 도입 계획 작성
- 전체 시스템을 10분 이내에 그림으로 설명

완료 기준: 면접에서 설계 대안, 실패 사례, 평가 결과까지 설명할 수 있다.

## 6. 학습 기록 템플릿

```markdown
# 학습 주제

## 내가 설명할 수 있는 것

## 아직 모르는 것

## 직접 작성한 테스트

## 직접 구현한 코드

## AI 리뷰에서 발견한 문제

## 다음에 혼자 구현할 항목
```
