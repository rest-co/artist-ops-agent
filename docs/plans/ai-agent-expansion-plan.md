# Artist Operations Agent — AI 에이전트 확장 기획

- 작성일: 2026-09-10
- 기준: `artist-operations-agent` 저장소의 현재 코드 (브랜치 `fix/collection-reliability-and-mail`)
- 상태: 기획만. 아직 구현하지 않음

> 파일 경로는 모두 저장소 루트 기준이다. 예: `app/routers/agent.py:32` = `artist-operations-agent/app/routers/agent.py`의 32번째 줄

---

## 0. 용어

| 용어 | 뜻 |
|---|---|
| 도구 (Tool) | LLM이 호출할 수 있게 이름·설명·입력 형식을 붙여둔 함수. 예: "뉴스 검색" |
| Function Calling | LLM에게 도구 목록을 주면, LLM이 "이 도구를 이 값으로 불러라"라고 답하는 방식 |
| 에이전트 루프 | 도구 실행 결과를 다시 LLM에 넣고, LLM이 다음 행동을 정하는 반복 |
| 라우팅 | 질문을 어느 기능으로 보낼지 정하는 것. 지금은 키워드 규칙으로 한다 |
| fast path | LLM을 거치지 않고 규칙으로 바로 처리하는 빠른 경로 |
| 승인 대기 (Human-in-the-loop) | 위험한 행동은 AI가 바로 하지 않고 사람이 승인해야 실행되는 구조 |

---

## 1. 지금은 어디까지 에이전트인가

에이전트는 보통 **LLM이 도구를 고르고 → 실행 결과를 보고 → 다음에 무엇을 할지 다시 정하는 반복**을 말한다. 지금 프로젝트는 그중 앞부분만 있다.

| 요소 | 지금 상태 | 위치 |
|---|---|---|
| 도구 | 위키 4개만 도구 형식. 뉴스·YouTube는 함수를 직접 호출 | `app/services/wiki_agent.py:15`, `app/routers/agent.py:70` |
| 판단 | 키워드 규칙이 영역을 정함. LLM은 위키 안에서만 고름 | `app/routers/agent.py:32` (`_route`) |
| 반복 | 도구를 **한 번** 실행하고 끝 | `app/services/wiki_agent.py:176` (`tool_calls[0]`) |
| 기억 | 대화를 DB에 저장만 하고 다음 질문에 넣지 않음 | `app/routers/agent.py:153`, `:169` |
| 행동 | 위키 재수집 하나 | `check_wiki_changes` |
| 먼저 알리기 | 규칙으로 알림·검토 작업 생성 | `app/services/operations.py:40` (`sync_operational_state`) |

### 지금 구조로 안 되는 질문의 예

```text
"이번 주 뉴스에 많이 나온 주제, 유튜브 반응도 좋았어?"

_route()가 YOUTUBE_MARKERS("유튜브")를 먼저 발견
→ youtube 분기로 감 → _youtube()만 실행
→ 뉴스는 보지 않고 답함
```

```text
"어제 수집 제대로 됐어? 안 됐으면 다시 돌려줘"

수집 여부는 셀 수 있지만(news_coverage)
"다시 돌리기"라는 행동으로 이어지지 않음
```

### 이미 있어서 재사용할 수 있는 것

| 이미 있는 것 | 에이전트에서 쓸 곳 |
|---|---|
| `ChatMessage.conversation_id` | 대화 기억 |
| `ReviewTask` 모델 + 관리자 인증 | 쓰기 작업 승인 대기 |
| `AgentAlert` 모델 (중복 방지 키 포함) | 먼저 알리기 |
| `weekly_content_plan` (LLM 기획안) | 운영형 에이전트의 판단 |
| `run_collection.py`의 수집 직후 지점 | 수집 후 자동 점검 시점 |
| 근거 없으면 모른다고 답하는 규칙 (ADR-0005) | 루프의 최종 답변 검증 |

---

## 2. 목표 그림

```text
질문 ─→ 규칙으로 바로 답할 수 있나? ─ 예 → 기존 경로 (빠름, LLM 없음)
             │ 아니오
             ▼
        LLM: 어떤 도구가 필요하지?
             ▼
        도구 실행 → 결과를 LLM에 다시 넣음 ─┐
             ▲                              │ 최대 4번
             └──── 더 필요하면 반복 ────────┘
             ▼
        근거 붙인 최종 답변
        (쓰기 작업은 실행하지 않고 승인 요청으로)
```

**규칙 라우팅은 없애지 않는다.** ADR-0003에서 `qwen3:4b`에게 도구 선택을 맡겼더니 약 101초가 걸려 만든 fast path다. 명확한 질문은 계속 규칙으로 보내고, 애매하거나 여러 영역에 걸친 질문만 루프로 보낸다.

다만 그때와 조건이 달라졌다. 지금은 `gpt-5.6-luna`를 쓰고 있어 도구 선택이 훨씬 빠를 수 있다. ADR-0007의 결론처럼 "쓸 수 있는 모델에 따라 선이 움직인다". 0단계 기준선을 재고 나서 규칙과 LLM의 경계를 다시 정한다.

---

## 3. 단계별 계획

각 단계는 따로 끝나고, 앞 단계만 해도 쓸 수 있게 나눴다.

### 0단계 — 기준선 만들기

**왜:** 바꾸기 전 점수가 없으면 좋아졌는지 말할 수 없다. 포트폴리오에 넣을 before/after 수치도 여기서 나온다.

**할 일**
- 실제로 물어볼 질문 20~30개와 기대 답을 정리
  - 영역 하나짜리 (예: "A아티스트 학력 알려줘")
  - 여러 영역 (예: 위의 뉴스+유튜브 질문)
  - 수집 여부 (예: "8월 19일 기사 수집했어?")
  - 없는 내용 (모른다고 답해야 정답)
- 현재 코드로 돌려서 정답 여부·응답 시간을 기록

**바꿀 파일**
- 새로: `evaluation/agent-questions.json`
- 새로: 질문을 돌리고 결과를 표로 남기는 스크립트 하나

**완료 기준:** "현재 N개 중 M개 정답, 평균 X초"가 숫자로 남음

---

### 1단계 — 도구 목록 한곳에 모으기

**왜:** LLM이 고르려면 모든 기능이 같은 형식의 도구여야 한다. 이 단계에서는 **동작이 바뀌지 않는다.**

**도구 목록**

| 도구 | 지금 있는 함수 | 읽기/쓰기 |
|---|---|---|
| `search_news` | `answer_news_question` | 읽기 |
| `count_news_coverage` | `answer_coverage_question` | 읽기 |
| `get_youtube_reaction` | `app/routers/agent.py`의 `_youtube` (라우터에서 서비스로 옮김) | 읽기 |
| `search_wiki` | `answer_wiki_question` | 읽기 |
| `get_latest_wiki_changes` | `wiki_agent.py` | 읽기 |
| `analyze_wiki_change` | `wiki_agent.py` | 읽기 |
| `get_collection_status` | 새로 만듦 (뉴스·YouTube 실행 기록 조회) | 읽기 |
| `check_wiki_changes` | `check_document` | **쓰기** |
| `run_news_collection` | `execute_news_run` | **쓰기** |
| `send_news_mail` | `send_news_mail` | **쓰기** |

**바꿀 파일**
- 새로: `app/services/agent_tools.py` — 도구 스키마와 실행 함수를 연결
- `app/services/wiki_agent.py` — `TOOLS`를 새 파일로 옮김
- `app/routers/agent.py` — `_youtube`를 서비스로 옮기고 도구 호출로 바꿈

**완료 기준:** 0단계 점수가 그대로 (리팩터링이라 떨어지면 안 됨)

---

### 2단계 — 반복 실행 루프

**왜:** 에이전트의 핵심. 여러 도구를 이어서 쓰게 된다.

**할 일**
- 도구 결과를 `tool` 메시지로 LLM에 다시 넣고 반복. **최대 4단계**로 제한
- `auto` 분기와 여러 영역에 걸친 질문을 루프로 보냄
- 우선 `openai_compatible` provider만 지원 (`qwen3:4b`는 ADR-0003에서 이미 느렸음)
- LLM이 안 되면 기존 규칙 경로로 되돌아감
  - 2026-09-09에 `gpt-5.4-mini`가 프록시에서 사라져 요약이 전부 실패한 일이 있었다. 루프가 LLM에 의존하면 같은 일로 채팅 전체가 멈춘다
- 기존 안전장치 유지
  - 근거가 없으면 모른다고 답하기
  - 장애를 "내용 없음"으로 위장하지 않기 (ADR-0005)
- 각 단계의 도구 이름·소요 시간을 로그로 남김

**바꿀 파일**
- 새로: `app/services/agent_loop.py`
- `app/routers/agent.py` — `auto` 분기와 여러 영역 질문을 루프로 연결
- `app/services/ollama.py` — 도구 결과 메시지(`tool_call_id`) 주고받기 지원

**완료 기준:** 여러 영역 질문의 정답률이 0단계보다 오름. 단계 수·시간이 로그에 남음

---

### 3단계 — 대화 기억

**왜:** "그럼 그 기사 요약해줘"처럼 앞 대화를 이어받으려면 필요하다.

**할 일**
- 같은 `conversation_id`의 최근 메시지 몇 개를 LLM에 넣음
- 어떤 도구를 어떤 순서로 썼는지 저장 (디버깅·화면 표시용)

**바꿀 파일**
- `app/routers/agent.py` — 이전 메시지 불러오기
- `app/models.py` — `ChatMessage`에 `steps_json` 컬럼 추가
  - Alembic이 없으므로 `runbook.md`의 "스키마 변경" 순서를 따라야 함

**완료 기준:** 후속 질문 테스트 3~5개 통과

---

### 4단계 — 쓰기 작업은 승인받고 실행

**왜:** "수집 안 됐으면 다시 돌려줘"를 하려면 행동이 필요한데, AI가 자동으로 메일을 보내거나 수집을 돌리면 위험하다.

**할 일**
- 쓰기 도구는 바로 실행하지 않고 **승인 대기 작업**을 만듦
- 관리자 모드에서 승인/거절 버튼으로 실행
- ADR-0016(읽기 전용이 기본, 상태 변경은 관리자만)과 맞춤

**바꿀 파일**
- `app/services/agent_tools.py` — 쓰기 도구는 `ReviewTask` 생성으로 대체
- `app/routers/operations.py` — 승인 시 실제 실행
- 관리자 화면 JS — 승인/거절 버튼

**완료 기준:** 비관리자는 쓰기 도구를 실행할 수 없음을 테스트로 확인

---

### 5단계 — 먼저 알려주는 에이전트

**왜:** 묻기 전에 알려주는 것이 운영 에이전트다운 부분이다.

**할 일**
- 수집이 끝난 직후, 에이전트가 오늘 데이터를 훑음
  - 기사가 평소보다 많은 날
  - 부정 댓글이 늘어난 영상
  - 중요도가 높은 위키 변경
- 판단 결과를 이유와 함께 `AgentAlert`에 저장
- 뉴스레터 맨 위에 한 줄 요약으로 넣음

**바꿀 파일**
- `scripts/run_collection.py` — 메일 보내기 전 점검 호출
- `app/services/operations.py` — `sync_operational_state`, `weekly_content_plan` 확장
- `app/services/news_mailer.py` — 뉴스레터 상단에 알림 영역

**완료 기준:** 지난 데이터로 돌렸을 때 실제로 기사가 몰린 날을 잡아냄
- 예: 09-07 구간 45건, 09-01 구간 35건 (평소 2~18건)

---

## 4. 이번엔 하지 않을 것

| 항목 | 이유 | 다시 볼 때 |
|---|---|---|
| LangGraph 도입 | 루프 자체는 수십 줄 규모. 프레임워크 학습 비용이 더 큼 | 분기·병렬 실행이 필요해질 때 |
| 여러 에이전트 협업 | 도구 10개 규모에서는 하나로 충분 | 도구가 수십 개로 늘 때 |
| MCP 서버 | 1단계가 끝나면 쉽게 붙일 수 있음 | Claude Desktop 등 외부에서 쓰고 싶을 때 |
| 다른 아티스트로 일반화 | 이름이 `news_grouping.py`와 JS에 박혀 있음. 에이전트와 별개 작업 | 두 번째 아티스트가 생길 때 |

---

## 5. 시작 전에 정리할 것

### 5-1. 커밋하지 않은 변경

2026-09-10 기준으로 코드·테스트 12개, 문서 10개 파일이 커밋되지 않은 채 남아 있다. LLM 재시도, 수집 직후 메일, 화면 문구 수정, `.news_con` 본문 선택자 등이다.

이 위에 에이전트 작업을 얹으면 섞인다. 새 브랜치를 만들기 전에 커밋할지, 따로 보관할지 정해야 한다.

### 5-2. 멈춘 실행(좀비 `running`) 문제

워커가 `database is locked`로 죽으면 실행 상태가 `running`에 남아 다음 수집을 전부 막는다. 복구 함수가 앱 시작 시에만 돈다.

에이전트가 수집 도구를 부르기 시작하면 더 자주 날 수 있다. 로드맵에서도 P0다.
- 참고: `docs/retrospectives/stuck-running-run-blocks-collection.md`

### 5-3. LLM 호출 수 증가

질문 하나에 LLM 호출이 최대 4~5번으로 늘어난다. 지금은 토큰·비용을 재지 않는다. 2단계에서 호출 수·시간 기록을 같이 넣는다.

---

## 6. 결정해야 할 것

**추천 순서: 0 → 1 → 2.** 여기까지가 "도구를 이어 쓰는 에이전트"이고, 3~5단계는 그 위에 붙인다.

그다음은 방향에 따라 달라진다.

| 방향 | 설명 | 순서 |
|---|---|---|
| 대화형 | 묻고 답하기가 똑똑해지는 쪽 | 0 → 1 → 2 → 3 → 4 → 5 |
| 운영형 | 알아서 살피고 알려주는 쪽 | 0 → 1 → 5 → 2 → 4 → 3 |

운영형은 5단계를 루프 없이도 먼저 만들 수 있다. 수집 직후에 LLM이 한 번 판단하는 구조라 2단계가 꼭 필요하지 않다.

---

## 7. 관련 문서

| 문서 | 내용 |
|---|---|
| `docs/adr/0003-deterministic-tool-routing.md` | 규칙 라우팅을 만든 이유 (101초) |
| `docs/adr/0005-preserve-failure-semantics.md` | 근거 없음과 장애 구분 |
| `docs/adr/0007-llm-news-grouping.md` | 모델에 맡길지 규칙으로 할지의 경계 |
| `docs/adr/0016-read-only-by-default-admin-writes.md` | 읽기 전용 기본 |
| `docs/adr/0020-route-ambiguous-agent-questions-before-news-search.md` | 애매한 질문 처리 |
| `docs/agent-and-rag-flow.md` | 현재 채팅·RAG 흐름 |
| `docs/prompts-and-tools.md` | 현재 도구 명세 (단일 도구 실행 한계 명시) |
| `docs/known-limitations-and-roadmap.md` | 알려진 한계와 우선순위 |
