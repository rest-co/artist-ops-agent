# 개발 가이드

## 원칙

- 기능보다 요구사항과 실패 의미를 먼저 정의한다.
- TDD의 RED → GREEN → REFACTOR 순서를 지킨다.
- 근거 없음, 미색인, timeout을 섞지 않는다.
- 새 추상화와 의존성은 측정된 필요가 있을 때만 추가한다.
- 주석은 코드의 번역보다 설계 이유와 불변 조건을 설명한다.

## 개발 흐름

1. `docs/requirements.md`에 요구사항 또는 인수 조건을 추가한다.
2. 가장 작은 실패 테스트를 작성하고 실패를 확인한다.
3. 최소 구현으로 통과시킨다.
4. 관련 테스트와 전체 테스트를 실행한다.
5. 필요하면 ADR, API, 데이터 모델 문서를 갱신한다.
6. CHANGELOG에 사용자 관점 변경을 기록한다.

## 검증

```bash
python scripts/check_docs.py
python -m pytest -q
node --check app/static/app.js
```

## 코드 스타일

- Python 3.11+ 타입 힌트를 사용한다.
- router는 HTTP 책임, service는 도메인 로직을 가진다.
- 외부 HTTP 오류는 도메인 예외로 변환한다.
- DB 쓰기 뒤 commit/rollback 경계를 명확하게 한다.
- 테스트 가능하도록 외부 client와 fetcher를 주입할 수 있게 한다.
- 관련 없는 리팩터링과 대량 포맷 변경을 함께 하지 않는다.

## 테스트 이름

행동과 기대 결과를 이름에 포함한다.

```python
def test_search_parent_document_includes_linked_child_and_document_name():
    ...
```

## 문서 규칙

- 현재 구현과 계획을 명확하게 구분한다.
- 수치에는 실행 날짜·환경·명령을 남긴다.
- API 최신 계약은 OpenAPI와 대조한다.
- 비밀정보와 실제 인증 값은 문서에 넣지 않는다.

## 커밋 예시

```text
feat: collect depth-one detail documents
fix: preserve Ollama timeout semantics
test: cover linked document family search
docs: document Agent routing decisions
```
