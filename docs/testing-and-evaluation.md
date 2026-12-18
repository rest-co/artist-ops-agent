# 테스트·평가 전략

## 1. 목표

이 프로젝트의 품질은 단순 HTTP 200이 아니라 다음 의미를 보존하는지로 판단한다.

- 올바른 문서와 문단을 검색하는가
- 저장 범위 밖의 지식을 만들지 않는가
- timeout을 근거 없음으로 위장하지 않는가
- 연결 문서를 깊이 1까지만 수집하는가
- 변경이 발생한 문서를 표시하는가

## 2. 테스트 피라미드

| 수준 | 대상 | 주요 테스트 |
|---|---|---|
| 단위 | diff, 청킹, 점수, HTML 파싱 | `test_wiki_diff.py`, `test_wiki_rag.py`, `test_wiki_scraper.py` |
| 영속성 | SQLAlchemy 모델, 청크 중복 방지 | `test_rag_models.py`, `test_wiki_rag_persistence.py` |
| 서비스 | 링크 동기화, 깊이 1, Agent 라우팅, 근거 생성 | `test_wiki_linked_documents.py`, `test_wiki_agent.py`, `test_wiki_chat.py` |
| 외부 연동 | 일시적 LLM 실패 재시도와 재시도하지 않을 실패의 구분 | `test_ollama_retry.py` |
| API | 질문, 채팅 저장·조회, overview | `test_chat_api.py`, `test_dashboard.py` |
| 정적 UI | 채팅 컨텍스트, 문서 트리, 출처 문서명 | `test_chat_frontend.py` |
| 수동 E2E | 실제 나무위키·Ollama·브라우저 | `evaluation/manual-e2e.md` 절차 |

## 3. 핵심 회귀 테스트

- `test_check_document_fetches_new_detail_document_without_following_grandchildren`
- `test_search_parent_document_includes_linked_child_and_document_name`
- `test_grounded_answer_does_not_report_timeout_as_missing_evidence`
- `test_select_tool_routes_document_content_questions_without_llm`
- `test_dashboard_renders_document_tree_and_change_document_name`
- `test_does_not_retry_client_error` — 4xx까지 재시도하면 실패를 늦출 뿐이다

## 4. 자동 검증 명령

```bash
python -m pytest -q
node --check app/static/app.js
```

특정 기능의 TDD 루프:

```bash
python -m pytest tests/test_wiki_linked_documents.py -q
python -m pytest tests/test_wiki_chat.py -q
python -m pytest tests/test_wiki_agent.py -q
```

## 5. RAG 평가셋

고정 질문은 `evaluation/datasets/wiki-qa.json`에 둔다. 각 항목은 다음을 포함한다.

- 질문
- 검색 범위
- 기대 문서·문단·키워드
- 찾지 못해야 하는지 여부
- 외부 네트워크가 필요한지 여부

## 6. 평가 지표

| 지표 | 계산 |
|---|---|
| Retrieval Hit@5 | 기대 문서·문단이 상위 5개에 포함된 비율 |
| Document Accuracy | 최상위 근거 문서가 기대 문서인 비율 |
| Citation Validity | 반환된 인용이 실제 검색 source에 존재하는 비율 |
| Abstention Accuracy | 근거 없는 질문을 거부한 비율 |
| Tool Accuracy | 기대 Tool을 선택한 비율 |
| Timeout Transparency | timeout을 시스템 오류로 노출한 비율 |
| P50/P95 Latency | 검색·생성·전체 응답 시간 |
| Crawl Scope Accuracy | 손자·외부·일반 링크를 수집하지 않은 비율 |

## 7. 실험 규칙

1. 모델·프롬프트·코드 버전을 기록한다.
2. 질문셋을 변경하면 이전 결과와 분리한다.
3. 평균만 쓰지 않고 실패 질문을 함께 남긴다.
4. 검색과 생성 평가를 분리한다.
5. 로컬 CPU·메모리 등 환경을 기록한다.
6. timeout은 오답이나 근거 없음으로 계산하지 않고 시스템 실패로 분리한다.

## 8. 현재 확인된 기준선

2026-08-03 문서화 직전 실행 결과:

```text
35 passed, 1 warning
node --check app/static/app.js: passed
```

경고는 pytest 캐시 경로 권한 문제이며 테스트 실패는 아니다. 실제 나무위키 재수집 후 루트 1개와 직접 연결된 하위 문서 4개가 트리에 표시되고 브라우저 JavaScript 오류가 0건인 것을 확인했다.

## 9. 개발 과정의 실측 기록 감사

이 절은 2026-08-21에 과거 대화 기록과 저장소 문서를 대조해 확인한 숫자만 기록한다. 설정값·권장 목표·추측값은 실측 결과로 취급하지 않는다.

### 응답 시간

| 시점·근거 | 대상·기준 | 결과 | 후속 결정 |
|---|---|---:|---|
| 개발 과정 측정이 보존된 `docs/adr/0003-deterministic-tool-routing.md` | `qwen3:4b` Function Calling Tool 선택 시간 | 약 101.74초 | 명시적 의도는 결정적 문자열 routing으로 먼저 처리 |
| 같은 개발 과정 기록 | 후속 Ollama 호출 | 약 120초 후 timeout | 애매한 요청에만 Function Calling 사용 |

`300초` YouTube timeout과 `20초` Wiki HTTP timeout은 설정값이며 실제 latency 측정값이 아니다. 모델별 평균, 단계별 평균, P50/P95 latency는 측정 기록이 없다.

### 실패율·오류 빈도

정량적인 LLM/API 실패율과 오류별 발생 빈도는 측정 기록이 없다. 확인된 테스트 실행 결과는 다음과 같다.

```text
이전 기준선: 35 passed, 1 warning
이후 실행 보고: 110 passed, 1 warning
현재 브랜치에서 python -m pytest: 141 passed, 1 warning
```

위 숫자는 회귀 테스트 통과 건수이지, LLM task success rate나 운영 실패율이 아니다. `warning`은 pytest cache 경로 권한 문제다.

### 모델 비교

다음 모델·provider 구성은 확인되지만 비교 실험 결과는 없다.

```text
뉴스 요약: qwen3:8b
YouTube 분석: qwen3:4b
임베딩: qwen3-embedding:0.6b
기본 provider: Ollama
선택 provider: OpenAI 호환 endpoint
```

`qwen3:4b`와 `qwen3:8b`, Ollama와 GPT, embedding 모델 사이의 정확도·latency·비용·성공률 비교는 측정 기록이 없다.

### 프롬프트·결과 비교

Tool routing, LLM grouping, fallback, timeout 의미 보존에 대한 변경 과정과 문제 사례는 기록되어 있다. 그러나 프롬프트 변경 전후의 점수·성공률·latency를 같은 평가셋으로 비교한 기록은 없다.

### 건수 기반 품질 결과

뉴스 본문 추출·요약·그룹화, YouTube 댓글 분석, Agent routing, RAG 답변에 대해 `성공 건수 / 전체 건수` 형태로 남은 품질 측정 기록은 없다.

문서 생성 작업의 `총 800문항`과 채용공고 조사 표본의 `13건` 등은 이 서비스의 성능·품질 지표가 아니므로 평가 결과에 포함하지 않는다.

### 측정 범위의 결론

현재 프로젝트는 원인 분석·실패 의미 보존·회귀 테스트·설계 trade-off 기록은 갖추고 있다. 반면 다음은 아직 미측정이다.

- 고정 LLM 평가셋 결과
- 모델·프롬프트 변경 전후 비교
- P50/P95 및 단계별 latency
- 운영 실패율·오류 빈도
- token 사용량·요청 비용
- 실제 GPT OAuth provider E2E 품질

## 라우팅 평가 (2026-10-30 추가)

질문을 어느 영역으로 보내는지, 위키 질문은 어떤 도구를 고르는지 채점한다.
수집·검색을 실제로 실행하지 않아 DB와 외부 API를 건드리지 않는다.

```powershell
$repo = "C:\path\to\artist-ops-agent"
docker run --rm -v "${repo}:/src:ro" -v "${repo}\evaluation\results:/out" `
  -e PYTHONPATH=/work -e PYTHONIOENCODING=utf-8 -e EVAL_RESULT_DIR=/out `
  -e OPENAI_COMPATIBLE_BASE_URL=http://host.docker.internal:10531/v1 `
  -e OLLAMA_BASE_URL=http://host.docker.internal:11434 `
  --entrypoint sh artist-operations-agent-api -c 'cp -r /src /work && cd /work && python scripts/run_eval.py 3'
```

일회용 컨테이너는 compose 환경변수를 받지 않는다. 프록시 주소를 넘기지 않으면
컨테이너 자신(127.0.0.1)을 찾아 `Connection refused`가 난다. 결과 파일도
`EVAL_RESULT_DIR` 없이는 컨테이너 안에 쓰여 사라진다.

LLM 출력은 같은 질문에도 흔들리므로 여러 번(기본 3회) 돌려 최소·최대를 함께 본다.

### 기준선 (2026-10-30, gpt-5.6-luna)

| 항목 | 값 |
|---|---|
| 영역 라우팅 | 21/22 (95%), 3회 모두 동일 |
| 도구 선택 | 4/4 (100%), 3회 모두 동일 |
| 오류 | 0회 / 75건 |

편차가 0인 이유는 대부분 규칙이 처리하기 때문이다. 도구 선택 4건 중 3건은
규칙이 0초에 끝내고, LLM이 실제로 판단한 것은 1건(1.83초)뿐이다. **모델을
재려면 애매한 질문을 더 넣어야 한다.**

### 기준선이 드러낸 것

- `r-003 "이번 주 수집 잘 돌았나?"` -> coverage 로 가야 하는데 auto 로 간다
- `r-012 "나무위키에 뭐가 바뀌었어?"` -> 규칙이 `바뀐`만 알고 `바뀌었어`를 모른다
- 두 영역을 엮는 질문과 행동으로 이어지는 질문(3개)은 지금 구조로 불가능하다.
  점수에서 제외하고 목록으로만 보여준다

## 평가셋 확대 (2026-11-27)

10-30 기준선의 결론이 "모델을 재려면 애매한 질문을 더 넣어야 한다"였다. 그래서
25문항에서 45문항으로 늘렸다.

핵심은 **규칙이 가로채지 않는 위키 질문**이다. 영역은 위키로 잡히게 하면서
`_route_explicit_intent`의 marker(`논란`, `문서`, `내용`, `변경`+`최근`,
`다시 확인` 등)를 피하도록 문장을 골랐다. 그러면 도구 선택이 모델까지 간다.

| 질문 | 규칙을 피하는 이유 | 기대 도구 |
|---|---|---|
| 나무위키 어디가 **달라졌는지** 알려줘 | 규칙은 `변경`과 `달라진`을 함께 요구 | `get_latest_wiki_changes` |
| 나무위키 **바뀐 게 중요한지** 봐줘 | `변경`이 없다 | `analyze_wiki_change` |
| 위키 지금 상태 한번 **새로 가져와줘** | `다시 확인`·`재확인`이 아니다 | `check_wiki_changes` |
| **위키에서 데뷔 시기** 알려줘 | 문서 질의 marker가 없다 | `search_wiki_document` |

실행기도 규칙 경로와 모델 경로를 나눠 집계하도록 고쳤다. 규칙이 맞힌 것을
모델 점수로 읽으면 안 되기 때문이다.

### 기준선 (2026-11-27, gpt-5.6-luna, 45문항 × 3회)

| 항목 | 값 | 10-30 대비 |
|---|---|---|
| 영역 라우팅 | 40/41 (98%) | 21/22 (95%) |
| 도구 선택 | 9/10 (90%) | 4/4 (100%) |
| └ 모델이 고른 것 | 6/7 (86%) | 1/1 — 측정 불가 수준 |
| └ 규칙이 가로챈 문항 | 3/10 | 3/4 |
| 모델 호출 시간 | 7건 14.7초 (건당 2.1초) | 1건 1.83초 |
| 오류 | 0회 / 135건 | 0회 / 75건 |

3회 모두 같은 결과였다. 도구 정답률이 100%에서 90%로 내려간 것은 나빠진 게
아니라, **전에는 모델이 틀릴 기회조차 없었다**는 뜻이다.

### 이번 평가가 드러낸 것

- `r-039 "나무위키 바뀐 게 중요한지 봐줘"` -> 모델이 `analyze_wiki_change` 대신
  `get_latest_wiki_changes`를 고른다. 3회 모두 같다. 두 도구의 설명이 모델에게
  충분히 구별되지 않는다는 신호다
- `r-003 "이번 주 수집 잘 돌았나?"` -> 10-30과 같은 실패가 남아 있다.
  `COVERAGE_MARKERS`에 이 표현이 없다. ADR-0006이 적어둔 "표현 목록을 사람이
  관리해야 한다"는 부담이 그대로 드러난다
- `r-012`는 이제 맞는다. 규칙이 못 잡아 모델로 넘어가고, 모델이 바르게 고른다.
  규칙을 늘리는 것만이 답이 아니라는 반대 방향의 사례다
- 영역이 둘 이상인 질문은 4개로 늘렸다(`multi`). 점수에서 제외하고 목록으로만
  보여준다. 루프(`/api/agent/loop`)가 기본 경로가 되면 이 항목들이 점수에 들어온다
  → 11-29에 들어왔다. 아래를 본다

### 교차 질문이 점수에 들어왔다 (2026-11-29, ADR-0032)

영역 marker가 둘 이상 걸리는 질문을 대화 창에서 루프로 보내기 시작했다.
`multi` 세 문항은 `expected_area: "loop"`이 되고 `OUT_OF_SCOPE`에서 빠졌다.

| 항목 | 11-28 | 11-29 |
|---|---|---|
| 영역 라우팅 | 40/41 (98%) | 43/44 (98%) |
| 도구 선택 | 9/10 (90%) | 9/10 (90%) |
| └ 모델이 고른 것 | 6/7 (86%) | 6/7 (86%) |
| 질문 재작성 | 6/6 (100%) | 6/6 (100%) |
| 오류 | 0회 / 135건 | 0회 / 135건 |
| 점수에서 뺀 문항 | 4개 | 1개 |

**정답률은 그대로이고 재는 범위가 넓어졌다.** 늘어난 3문항(r-023, r-024, r-045)이
3회 모두 맞는다. 남은 1개는 r-025로, 수집을 다시 돌리는 도구가 없어 루프로도
처리하지 못한다. 평가셋에 넣어두고 점수에서만 뺀다.

실행기를 `--repeat 3` 처럼 부르면 안 된다. 반복 횟수는 이름 없는 첫 인자다.

```bash
python scripts/run_eval.py 3
```

## 질문 재작성 평가 (2026-11-27 추가)

멀티턴을 넣으면서 평가셋이 하나 늘었다
(`evaluation/datasets/question-rewrite.json`, 6문항). `run_eval.py`가 라우팅
평가 뒤에 이어서 돌린다.

재는 것은 **후속 질문이 혼자 설 수 있게 바뀌었나**다. 정답 문장을 고정하면
표현만 달라도 틀리게 센다. 그래서 반드시 들어가야 할 말이 들어갔는지만 본다.
`must_include`의 `|`는 어느 쪽이든 맞다는 뜻이다.

```json
{"question": "언제 불렀어?", "must_include": ["Sparkle|스파클"]}
```

문항 하나(`q-001`)는 실제로 틀린 대화에서 그대로 가져왔다. `jpop 노래 불렀어?`
다음에 `언제 불렀어?`를 물었더니 비긴어게인과 대표곡 이야기가 돌아왔다. 모델이
지어낸 게 아니라 **날짜가 든 엉뚱한 문단을 검색해 온 것**이었다. ADR-0005가
지켜져 있어 더 알아채기 어려웠다.

`q-004`는 반대 방향이다. 이미 혼자 서는 질문(`최신 뉴스 알려줘`)이 앞 대화에
끌려 위키 질문으로 바뀌지 않는지 본다. 재작성이 과하게 개입하는 쪽의 실패다.

라우팅 평가와 달리 **반복하지 않는다.** 편차를 보려면 `run_eval.py`를 다시
돌린다. 재작성 실패는 라우팅 오답보다 눈에 잘 띄므로 당분간 이렇게 둔다.

`agent-routing.json` 45문항은 전부 단일 질문이라 멀티턴을 재지 못한다. 두
평가셋을 합칠지는 정하지 않았다.

### 실행 시 주의

이미지에는 `evaluation/`이 들어 있지 않다(Dockerfile이 `app`과 `scripts`만
복사한다). 위의 일회용 컨테이너 명령은 저장소를 통째로 복사하므로 문제가 없지만,
돌고 있는 컨테이너에 `docker exec`로 돌리려면 `evaluation/`을 먼저 넣어야 한다.

```powershell
docker cp evaluation artist-operations-agent-api-1:/app/evaluation
```

**일회용 컨테이너로는 모델 경로를 재지 못한다.** `docker run --network host`를
줘도 Windows에서는 호스트의 `127.0.0.1:10531`(OAuth 프록시)에 닿지 않는다.
WSL VM 의 network namespace 라서 그렇다. 그렇게 돌리면 모든 LLM 호출이
`Connection refused` 로 실패하고 도구 선택·질문 재작성 점수가 통째로 0에
가깝게 나온다. 규칙 라우팅 점수만 유효하다.

모델 경로까지 재려면 **돌고 있는 컨테이너 안에서** 돌린다. 그 컨테이너는
프록시 주소를 환경에서 받아 쓴다.

```powershell
docker exec -e PYTHONPATH=/app -e PYTHONIOENCODING=utf-8 -e EVAL_RESULT_DIR=/tmp/evalout -w /app artist-operations-agent-api-1 python scripts/run_eval.py 3
```

돌리기 전에 프록시가 살아 있는지 본다. 꺼져 있으면 래퍼를 쓰거나
`npx openai-oauth --detach` 로 띄운다.

## 악성 댓글 판정 평가 (2026-12-03 추가)

세 번째 평가셋이다(`evaluation/datasets/youtube-abuse.json`, 50문항). 기준은
ADR-0033에 있다. **아티스트를 향한** 모욕·괴롭힘·협박만 악성이고, 정답 8건이다.

문항은 실제로 쌓인 라벨에서 뽑았다. 모델이 `abuse_type != "none"`으로 올린 것
38건과, 올리지 않은 부정적 댓글 12건을 섞었다. 정답은 사람이 정했다.

채점은 화면이 쓰는 조건 그대로 본다. `abuse_type != "none"` 이면 "악성 의심"으로
올라간다(`app/services/youtube_service.py`의 `_apply_analyses`). `risk_level`은
정렬에만 쓰므로 채점에 넣지 않는다.

```powershell
docker cp evaluation artist-operations-agent-api-1:/app/evaluation
docker exec -e PYTHONPATH=/app -e PYTHONIOENCODING=utf-8 -e EVAL_RESULT_DIR=/tmp/evalout -w /app artist-operations-agent-api-1 python scripts/run_eval.py 3
```

라우팅 평가와 달리 **반복하지 않는다.** 50문항에 모델 호출이 붙어 느리다.

### 기준선 (2026-12-03, gpt-5.6-luna, 50문항)

| | 과검출 | 놓침 | 정밀도 | 재현율 |
|---|---|---|---|---|
| 기준 세우기 전 | 23 | 0 | 26% | 100% |
| 기준 문장만 넣음 | 13 | 2 | 32% | 75% |
| 외모 예외 추가 | 16 | 0 | 33% | 100% |
| 경계 예시 추가 | 9 | 0 | 47% | 100% |

### 이번 평가가 드러낸 것

**문장으로 쓴 규칙과 예시로 보여준 규칙의 차이가 컸다.** 3차에서 바뀐 것은
경계 예시 6줄뿐이고 기준은 2차와 같다. 그런데 과검출이 16 → 9로 줄었고, 사라진
7건이 전부 `ㅋㅋ` 농담이다. "웃음 표시가 붙은 농담은 none"이라는 문장은 2차에도
이미 있었다. 프롬프트를 고칠 때 규칙 문장을 늘리기 전에 예시를 먼저 생각할 일이다.

**예시는 평가셋 문장을 그대로 쓰지 않았다.** 같은 모양으로 바꿔 썼다. 평가셋
문장을 프롬프트에 넣으면 점수만 오르고 실제 성능은 그대로다.

**재현율을 깎는 수정이 섞여 들어올 수 있다.** 1차에서 "ㅋㅋ 붙으면 농담"을 넣자
과검출은 23 → 13으로 줄었지만 외모 비하 2건을 놓쳤다(`왜케 나이들어 보이냐 ㅋㅋ`,
`외국 노래만 찾는 사람 ㅋㅋ`). 과검출 숫자만 보면 1차가 3차보다
좋아 보인다. 두 숫자를 같이 봐야 한다.

**평가 도중 프록시가 500을 뱉으면 문항이 통째로 빠진다.** 1차 측정에서 2건이
오류로 빠졌다(ADR-0026, CLAUDE.md 함정 7). 재시도로 풀리지 않는다. 오류 수가
0이 아니면 그 회차는 다시 돌린다.

남은 과검출 9건은 프롬프트로 더 줄이기 어렵다. 대상 필드(아티스트/제3자/작성자
자신)를 넣는 것이 다음 수다. ADR-0033의 "대안"에 적어뒀다.

## 쌓인 라벨 재분류 (2026-12-14, ADR-0035)

평가셋이 아니라 **실제 DB에 쌓인 라벨**을 현재 프롬프트로 다시 돌린 기록이다.

```powershell
docker compose exec api python -m scripts.reclassify_comments --dry-run   # 쓰지 않고 센다
docker compose exec api python -m scripts.reclassify_comments             # 반영
docker compose exec api python -m scripts.reclassify_comments --recount-only  # 집계만
```

대상은 그때 악성으로 찍혀 있던 124건(gpt-5.6-luna, 한 건씩, 오류 0건).

| | 쓰기 없이(1회차) | 반영(2회차) |
|---|---|---|
| 풀림 (`none`) | 93 | 89 |
| 라벨 유지 | 31 | 35 |

| | 전 | 후 |
|---|---|---|
| 후보 계정 | 107 | 27 |
| 검토 항목(`youtube_author`) | 107 | 27 |

**같은 프롬프트에 같은 입력인데 두 회차가 4건 다르다.** 판정이 결정적이지 않다.
경계에 있는 건은 어느 쪽으로도 떨어지므로 한 회차의 숫자를 기준선으로 쓰지 않는다.
평가셋(50문항)과 달리 여기에는 정답이 없다. 이 숫자는 성능이 아니라 **잔해가 얼마나
남아 있었는지**를 재는 것이다.

유지된 35건 중 공격 유형(`insult`·`harassment`·`threat`)은 28건이고, 나머지 7건은
게이트 변경으로 집계에서 빠졌다(ADR-0035).

## 유형을 넷으로 줄인 뒤 (2026-12-15, ADR-0036)

악성 유형을 `none`·`insult`·`harassment`·`threat` 넷으로 줄이고 같은 35건을
다시 돌렸다(오류 0건).

| | 전 | 후 |
|---|---|---|
| 악성 라벨 | 35 | 25 |
| 후보 계정 | 27 | 24 |
| 검토 항목(`youtube_author`) | 27 | 24 |

| 라벨 변화 | 건수 |
|---|---|
| `insult` -> `insult` | 21 |
| `insult` -> `none` | 4 |
| `spam` -> `none` | 4 |
| `threat` -> `threat` | 2 |
| `harassment` -> `harassment` | 1 |
| `misinformation_suspected` -> `harassment` | 1 |
| `misinformation_suspected` -> `none` | 1 |
| `privacy` -> `none` | 1 |

비공격 7건 중 6건이 none 으로 빠지고 1건은 `harassment` 가 됐다. "아티스트를
깎아내리는 허위 주장은 harassment" 한 줄이 실제 댓글에서 작동한 것이다. 공격
유형이던 28건 중 4건도 none 으로 빠졌는데, 12-14 의 두 회차가 4건 달랐던 것과
같은 비결정성이다.

평가셋 50문항도 두 회차 돌렸다(gpt-5.6-luna, 회차당 약 190초).

| | ADR-0033 (12-03) | 1회차 | 2회차 |
|---|---|---|---|
| 맞게 잡음 | 8/8 | 6/8 | 7/8 |
| 과검출 | 9 | 9 | 9 |

과검출 9건 중 8건은 두 회차 공통이고 한 건만 교체됐다. 놓친 것은 a-1415
`외국 노래만 찾는 사람 ㅋㅋ ...` 로 두 회차 모두 같다. 문장에 적힌
대상이 "한국인"이라 "아티스트가 아닌 사람 대상은 none" 규칙에 걸린다. 고치지
않았다(ADR-0036 결과).

**평가셋은 컨테이너 이미지에 없다.** `docs/` 와 마찬가지로 `evaluation/` 이
이미지에서 빠져 있어 `docker compose exec api python -m scripts.run_eval` 가
`FileNotFoundError` 로 죽는다. 돌리기 전에 넣어 준다.

```powershell
docker cp evaluation artist-operations-agent-api-1:/app/evaluation
docker compose exec api python -m scripts.run_eval 1
```

## 검색을 바꿀 때는 결과를 전후로 대조한다 (2026-12-17, ADR-0037)

평가셋은 라우팅·질문 재작성·악성 판정을 재지, **뉴스 검색이 어떤 기사를 고르는지는
재지 않는다.** 저장소나 거리 계산을 바꿀 때는 따로 대조해야 한다.

방법은 간단하다. 바꾸기 전에 질문 여러 개를 돌려 상위 기사 id 를 적어두고, 바꾼 뒤
같은 질문으로 다시 받아 비교한다. LLM 답변까지 가면 비결정적이라 소용없으므로
**검색 단계에서 끊어서** 비교한다 — `search_news_chunks` → `merge_chunk_matches`
까지만 돌려 `article_id` 목록을 본다.

chromadb 를 걷어낼 때 질문 9개로 쟀다.

| | 건수 |
|---|---|
| 상위 10건이 완전히 같음 | 7 |
| 전수 비교 쪽이 더 가까운 기사를 찾아냄 | 2 |

**다를 때는 거리를 같이 봐야 판단이 선다.** `논란이 있었어?` 에서 새로 끼어든
id=1982 는 거리 1.3305 로, chroma 가 3위에 올린 id=712(1.3446)보다 가까웠다.
chroma 의 상위 30조각에는 아예 없었다. 거리 함수가 달라진 것이라면 순서가 통째로
흔들렸을 텐데 기존 결과의 상대 순서는 그대로였다 — HNSW 가 근사라서 놓친 것이
맞다는 근거다.

그러니 "결과가 달라졌다"로 끝내면 안 된다. 어느 쪽이 더 가까운지 거리로 가른다.
