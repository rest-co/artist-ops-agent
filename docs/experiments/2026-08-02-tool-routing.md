# 실험: Qwen3 Tool 라우팅 지연과 규칙 fast path

## 목적

논란 질문이 잘못된 Tool로 연결되고 후속 질문이 timeout 되는 원인을 분리한다.

## 환경

- 생성 모델: `qwen3:4b`
- Ollama chat timeout: 120초
- 질문 컨텍스트: `document_id=1`, `document_name=A아티스트`

## 관찰

| 입력 | Function Calling 결과 | 시간 |
|---|---|---:|
| 논란 같은 건 어떤 것이 있었어? | `get_latest_wiki_changes` 오분류 | 약 101.74초 |
| 원문에는 별도 문서를 참고하라고 하던데? | timeout | 약 120.03초 |

문서 내용 질문이 변경 조회로 분류되면서 `저장된 변경사항이 없습니다.`라는 의미적으로 잘못된 답을 반환했다.

## 변경

`_route_explicit_intent`를 추가해 명시적 문서 질문, 최근 변경, 재확인, 중요도 질문을 규칙으로 라우팅했다. 애매한 요청은 기존 Function Calling 테스트를 유지했다. Qwen3 chat payload에는 `think=false`를 적용했다.

## 결과

대표 논란 질문의 Tool 선택 경로가 `search_wiki_document`, 약 0.09초, HTTP 200으로 확인됐다. timeout을 근거 없음으로 변환하지 않는 회귀 테스트도 추가했다.

## 해석

작은 로컬 모델에 모든 control-plane 결정을 맡기는 것보다, 명확한 의도는 결정적 코드로 처리하고 의미적으로 애매한 부분에만 모델을 쓰는 것이 이 환경에 적합하다.
