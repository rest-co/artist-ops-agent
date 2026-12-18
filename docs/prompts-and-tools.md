# 모델·프롬프트·Tool 명세

## 1. 모델

| 역할 | 모델 | API |
|---|---|---|
| 답변·Tool 선택·변경 분석 | `qwen3:4b` | Ollama `/api/chat` |
| 청크·질문 임베딩 | `qwen3-embedding:0.6b` | Ollama `/api/embed` |

채팅 요청은 `stream=false`, `think=false`다. JSON이 필요한 경로는 `format=json`을 사용한다.

## 2. 변경 분석 프롬프트

`app/services/ollama.py::SYSTEM_PROMPT`는 importance, category, summary, reason, needs_review, review_items JSON을 요구한다. 입력 before/after는 항목별 3,000자로 제한한다.

모델 호출 실패 시 변경 자체를 버리지 않고 규칙 기반 summary, `importance=unknown`, `needs_review=true`, `llm_status=unavailable`을 저장한다.

## 3. RAG 답변 프롬프트

`app/services/wiki_chat.py::generate_grounded_answer`는 검색 결과 밖의 지식을 금지하고 다음 JSON을 요구한다.

```json
{
  "found": true,
  "answer": "한국어 답변",
  "source_indexes": [1, 2]
}
```

서버는 인용 번호 범위를 검증하고 실제로 인용된 source만 반환한다. 답변 또는 인용이 없으면 근거 없음으로 처리한다.

## 4. Agent Tool 계약

### `search_wiki_document`

```json
{"document_id": 1, "query": "논란 같은 건 어떤 것이 있었어?"}
```

저장 문서 내용 질문에 사용한다. 질문에 `문서명/하위 문서명 문서`가 명시되면 해당 등록 문서 ID로 검색한다.

현재 이름 기반 하위 문서 재지정은 전역 `WikiDocument.name`에서 찾으며, 해당 문서가 현재 루트의 실제 자식인지 관계를 다시 검증하지 않는다.

### `get_latest_wiki_changes`

```json
{"document_id": 1}
```

저장된 최근 변경을 조회한다. 현재 구현은 지정 문서 자체의 변경만 조회하며 자식 변경의 가족 집계는 대시보드 overview에서만 지원한다.

### `check_wiki_changes`

```json
{"document_id": 1}
```

외부 원문을 즉시 수집하고 DB를 갱신한다. 읽기 전용 Tool이 아니다.

### `analyze_wiki_change`

```json
{"document_id": 1, "change_id": 3}
```

저장된 변경의 중요도·이유·검토 필요 여부를 설명한다.

## 5. 의도 라우팅 우선순위

1. 재확인 표현
2. 변경 중요도·검토 표현
3. 최근 변경 표현
4. 문서 내용 marker
5. 나머지는 Function Calling

명시적 라우팅은 로컬 4B 모델의 긴 Tool reasoning과 오분류를 피하기 위한 결정적 fast path다.

현재 Function Calling은 첫 번째 Tool 호출 하나만 실행한다. Tool 결과를 다시 모델에 넣어 후속 Tool을 계획하는 다단계 Agent loop는 지원하지 않는다.

## 6. 컨텍스트 보안

브라우저가 전달한 현재 `document_id`는 Tool이 반환한 ID보다 우선한다. 이는 모델이 다른 ID를 생성해 화면 범위를 벗어나는 것을 막지만, 현재 API 자체에 인증·권한이 없으므로 보안 경계가 아니라 일관성 안전장치다.

## 7. 프롬프트 변경 절차

1. 변경 목적과 실패 질문을 실험 문서에 기록한다.
2. 고정 평가셋으로 변경 전 기준선을 측정한다.
3. 프롬프트를 한 변수만 바꾼다.
4. Tool 정확도, 인용 유효성, latency를 비교한다.
5. 결과가 개선되면 CHANGELOG와 ADR 또는 실험 기록을 갱신한다.
