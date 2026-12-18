# 오류 처리와 상태 의미

## 1. 원칙

**내용을 찾지 못함은 시스템 오류가 아니다. 시스템 오류는 내용 부재가 아니다.**

## 2. 오류 분류

| 상태 | 의미 | 현재 처리 |
|---|---|---|
| 문서 없음 | `document_id`가 DB에 없음 | 404 또는 Agent 안내 |
| 스냅샷 없음 | 등록됐지만 아직 수집되지 않음 | `WikiRagError` → 502 |
| 검색 source 없음 | 저장 범위에 관련 근거가 없음 | 고정 근거 없음 응답 |
| 하위 문서 미등록 | 질문에 명시된 문서가 DB에 없음 | 미색인 범위 안내 |
| HTML 본문 없음 | 사이트 구조 또는 응답 문제 | `WikiFetchError` → 502 |
| robots 불허 | 정책상 자동 수집 불가 | `WikiFetchError` → 502 |
| 임베딩 실패 | Ollama embed HTTP·형식 오류 | `WikiRagError` → 502 |
| 채팅 timeout | Ollama chat 실패 | `RuntimeError` → 502 |
| 중계 5xx·429 | OAuth 프록시 상위 서비스 불안정 | 5초 간격 3회 재시도 후 `RuntimeError` (ADR-0026) |
| 모델 접근 불가 | 설정한 모델이 없거나 권한 없음 | 프록시가 500으로 감싸서 재시도해도 같은 실패. 모델 설정 교체 필요 |
| 실행 중단 | 워커 스레드가 예외로 죽음 | `status`가 `running`에 남음. 시작 시에만 `failed`로 정리 |
| 답변 JSON 오류 | 모델 계약 불이행 | 현재 근거 없음 fallback |
| 변경 분석 실패 | 분석 모델 실패 | 규칙 fallback 저장 |
| DB 무결성 충돌 | 문서명·URL 중복 | 409 |

## 3. 계층별 예외

```mermaid
flowchart LR
    HTTP[httpx] -->|수집| WF[WikiFetchError]
    HTTP -->|임베딩| WR[WikiRagError]
    HTTP -->|채팅| RT[RuntimeError]
    WF --> API[HTTP 502]
    WR --> API
    RT --> API
    FORMAT[생성 JSON 오류] --> NF[근거 없음 fallback]
    ANALYZE[변경 분석 오류] --> FB[규칙 요약 + needs_review]
```

## 4. 알려진 의미 손실

- RAG 생성 JSON 오류는 현재 실제 근거 없음과 같은 고정 응답으로 변환된다. 향후 `generation_format_error` 상태를 분리해야 한다.
- 스냅샷 없음과 Ollama 장애가 모두 HTTP 502지만 detail 문자열로만 구분된다. 구조화된 error code가 필요하다.
- 채팅 Tool 실패 시 user 메시지는 저장되지만 assistant 오류 메시지는 저장되지 않는다.
- 스케줄러는 예외를 rollback한 뒤 로그·작업 이력을 남기지 않는다.
- 죽은 실행이 `running`으로 남으면 중복 실행 검사가 다음 수집을 막는다. 상태만 보고 프로세스가 살아 있는지는 확인하지 않기 때문이다. 앱 시작 때 전부 풀고, 뉴스 수집을 시도할 때 세 시간 넘은 것을 푼다(ADR-0027). 자세한 경위는 [끝나지 않는 "수집 중"](retrospectives/stuck-running-run-blocks-collection.md).

## 5. 권장 오류 응답 형식

향후 다음 계약을 도입한다.

```json
{
  "error": {
    "code": "OLLAMA_CHAT_TIMEOUT",
    "message": "로컬 모델 응답 시간이 초과되었습니다.",
    "retryable": true,
    "scope": {"document_id": 1}
  }
}
```
