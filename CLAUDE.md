# artist-operations-agent

아티스트 콘텐츠 운영 보조 에이전트. 뉴스·YouTube 댓글·나무위키를 매일 수집해
요약·분류하고, 하나의 대화 창에서 물어볼 수 있게 한다. 개인 PC의 Docker에서
돌고 Tailscale로만 접근한다.

**답변과 문서, 주석, 커밋 메시지는 한국어로 쓴다.**

## 문서 지도

| 무엇이 궁금할 때 | 어디를 보나 |
|---|---|
| 왜 그렇게 만들었나 | `docs/adr/` (37개, `README.md`에 날짜순 목록) |
| 무엇이 어떻게 망가졌나 | `docs/retrospectives/` |
| 매일 어떻게 돌리나, 장애가 났을 때 | `docs/runbook.md` |
| 지금 무엇이 부족한가 | `docs/known-limitations-and-roadmap.md` |
| 에이전트로 확장하려면 | `docs/plans/ai-agent-expansion-plan.md` |
| 구조·흐름 | `ARCHITECTURE.md`, `docs/agent-and-rag-flow.md` |

코드는 `app/routers`(HTTP), `app/services`(로직), `app/static`(화면),
`scripts`(정기 실행)로 나뉜다.

## 매일 운영

뉴스 수집은 Windows 작업 스케줄러가 00:00에 돌린다(ADR-0017). 앱 안의
스케줄러는 꺼져 있다. 저전력 대기에서 시간이 흐르지 않아 예정 시각을 놓치기
때문이다.

**손으로 돌릴 때도 정기 작업을 실행한다.**

```powershell
Start-ScheduledTask -TaskName ArtistOps-News
```

전날 00:00부터 오늘 00:00까지를 모으고, 끝나면 메일이 자동으로 나간다.
`docker exec`로 직접 돌리지 말 것. 예약 실행과 겹쳐 DB가 잠긴다. 작업 자체는
중복 실행을 막으므로 이 방법이 안전하다. 프록시와 Docker도 래퍼가 챙긴다.

지난 날짜를 채우는 법은 runbook의 "빠진 날짜 채우기"에 있다.

## 자주 밟는 함정

1. **저전력 대기(Modern Standby)** — 화면이 꺼지면 컨테이너 시간이 통째로
   멈춘다. 수집이 몇 시간 걸린 것처럼 보이면 대개 이것이다. 전원 이벤트
   (Kernel-Power 506/507)로 확인한다.
2. **Docker 엔진 응답 없음** — 대기를 반복하면 엔진이 뜬 채로 응답만 못 한다.
   재시작만으로는 안 풀리고 WSL까지 내려야 한다. 래퍼가 5분 기다린 뒤 이걸
   스스로 한다. 09-22 전까지는 이 복구가 버그로 한 번도 돌지 않았다
   (`docs/retrospectives/wrapper-died-before-docker-recovery.md`).
   래퍼에 `$ErrorActionPreference = "Stop"`을 되돌려 넣지 말 것.
   **읽기 전용 명령으로 판단하지 말 것.** `docker version`·`docker ps`는 엔진이
   반쯤 죽어도 답하고 `docker exec`·`docker run`만 멈춘다. 확인은 실제로 쓸
   경로로 한다. 저전력 대기 없이 깨어 있을 때도 생긴다
   (`docs/retrospectives/wrapper-waited-47-minutes-without-saying-anything.md`).
   **OAuth 프록시도 같다.** 프로세스가 떠 있는 채로 응답만 못 한다. 그 위에 하나
   더 띄워도 포트가 잡혀 있어 소용없다. 래퍼가 10531 을 듣는 프로세스를 끊고 다시
   올린다(`docs/retrospectives/oauth-proxy-was-awake-but-not-answering.md`).
3. **작업 동시 실행** — PC가 깨어나면 밀린 작업 셋이 한꺼번에 시작한다.
   래퍼의 mutex가 차례로 돌리고, 세 시간 넘은 `running`은 다음 수집이 실패로
   넘긴다(ADR-0027). 마지막 작업이 30분을 기다리다 포기할 수는 있다.
   경위는 `docs/retrospectives/stuck-running-run-blocks-collection.md`.
4. **로그가 비어 보임** — Claude 데스크톱 앱 안에서는 `%LOCALAPPDATA%` 접근이
   앱 전용 폴더로 우회된다. 스케줄러가 남긴 진짜 로그는 Docker로 읽는다(runbook).
5. **코드는 이미지에 구워진다** — `app/`이나 `scripts/`를 고쳤으면
   `docker compose up -d --build`를 해야 반영된다. 볼륨 mount가 아니다.
6. **기사 0건인 날은 메일을 보내지 않는다.** 실패가 아니다. 네이버 API에서
   최신 기사 날짜를 보면 확인된다.
7. **프록시 모델이 사라질 수 있다** — `/v1/models`에 있어도 접근 권한이 없을 수
   있고, 프록시가 그 거절을 500으로 감싼다. 재시도로 풀리지 않는다(ADR-0026).
8. **루프는 교차 질문에만 돈다** — 영역 marker가 둘 이상 걸리면 `_route`가
   `loop`을 돌려주고 `/chat`이 루프로 넘긴다(ADR-0032). 하나만 걸리면 규칙
   경로 그대로다. 화면을 통째로 `/loop`으로 옮기지 말 것. 루프는 매번 모델을
   부른다(ADR-0003).
9. **검색어는 사용자 문장 그대로다** — RAG에 들어가는 질의가 입력 문장이다.
   그래서 멀티턴은 대화 기록을 프롬프트에 붙여서는 해결되지 않고, 검색 전에
   질문을 다시 써야 한다(ADR-0031). 답변 프롬프트만 고치면 말투만 자연스러워
   지고 근거는 그대로 틀린다.
10. **본문이 깨지면 본문 없음이 된다** — EUC-KR인데 헤더에 charset이 없는 매체가
   있다(stoo.com, 셀럽미디어). 본문 파서는 `response.content`를 넘겨야 한다.
   `response.text`로 되돌리면 그 매체 본문이 전부 버려진다
   (`docs/retrospectives/euc-kr-bodies-were-silently-dropped.md`).
11. **프롬프트는 규칙 문장보다 예시가 듣는다** — 악성 댓글 기준을 문장으로
   써넣었을 때 과검출이 16건이었고, 같은 기준을 경계 예시 6줄로 보여주자 9건으로
   줄었다. 사라진 7건이 전부 `ㅋㅋ` 농담이다. 문장은 이미 "웃음 표시가 붙은 농담은
   none"이라고 쓰여 있었다(ADR-0033). 예시에 평가셋 문장을 그대로 쓰면 점수만 오른다.
12. **본문이 div 에만 있는 건 아니다** — tbs.seoul.kr 은 `ul > li` 에 담는다.
   선택자를 찾을 때 div·article·section만 훑으면 놓친다. 자식 태그 없이 직접
   텍스트를 많이 들고 있는 요소를 태그 가리지 않고 찾는 것이 빠르다.
13. **프롬프트를 고쳐도 쌓인 라벨은 안 바뀐다** — 기준을 고치면 다음 수집부터만
   적용된다. 화면에는 옛 기준으로 걸린 것이 계속 보인다. 12-03 에 과검출을 23 → 9로
   줄였는데도 후보 계정 107명이 그대로였다. 124건 중 123건이 12-03 이전 라벨이었다.
   `scripts/reclassify_comments.py` 로 다시 매긴다(ADR-0035).
14. **파생 데이터는 원본과 대조할 수 있어야 한다** — 뉴스 벡터를 chroma 에 따로
   두는 동안 48건이 `app.db` 에만 있고 검색에는 없는 상태로 남아 있었다. 색인이
   `run_id` 단위로 돌아 한 번 끊기면 다음 수집이 지나쳤고, DB 가 둘이라 어긋남을
   세어보려면 양쪽을 열어 집합 연산을 해야 했다. 지금은 `news_chunks` 를
   `LEFT JOIN` 하면 나오고, 색인이 그 기준으로 돈다(ADR-0037). 새 파생 테이블을
   만들 때 같은 질문을 먼저 한다 — "어긋났는지 어떻게 아나".
15. **화면이 안 바뀌면 브라우저 캐시를 의심한다** — `styles.css?v=` 를 올려도
   HTML 자체가 캐시에 남으면 그 HTML 이 옛 CSS 를 가리킨다. 페이지 응답에
   `Cache-Control: no-cache` 를 붙여 막았다(`app/main.py` 의 `_page`). 화면마다
   상태가 다르면(한 화면만 옛 모습) 거의 이것이다. Ctrl+Shift+R 로 먼저 가른다.
16. **수집 때 한 번 끊기면 지난 날짜는 다시 오지 않는다** — stoo.com 은 다섯 번에
   한 번꼴로 응답 도중 연결을 끊는다(같은 URL 이 1차 `RemoteProtocolError`, 2차
   200). `news_service` 에 빈 본문을 다시 받는 분기가 있지만 **같은 날짜 창을 다시
   모을 때만** 돌고, 정기 수집은 어제치만 모은다. 그래서 12-18 까지 18건이 본문도
   요약도 빈 채 13개 수집 창에 흩어져 있었다. 지금은 전송 오류만 세 번 시도하고
   (`FETCH_ATTEMPTS`), 남은 것은 `scripts/backfill_article_bodies.py` 로 채운다.
   상태 코드(404·403)는 재시도하지 않는다 — 다시 물어도 그대로다.

## 테스트

호스트에 pytest가 없다. 컨테이너에 저장소를 복사해서 돌린다.

```powershell
docker run --rm -v "C:\path\to\artist-ops-agent:/src:ro" --entrypoint sh artist-operations-agent-api -c 'cp -r /src /work && cd /work && pip install -q -r requirements-dev.txt && python -m pytest -q'
```

`test_check_document_fetches_new_detail_document_without_following_grandchildren`
하나는 실제 Ollama가 필요해 컨테이너에서 늘 실패한다. 예전부터 그랬다.

## 지켜온 규칙

- 근거가 없으면 없다고 답한다. 장애를 "내용 없음"으로 위장하지 않는다(ADR-0005).
- 명시적인 의도는 규칙으로 라우팅하고, 애매한 것만 모델에 맡긴다(ADR-0003).
- 읽기는 누구나, 상태 변경은 관리자만(ADR-0016).
- 악성은 아티스트를 향한 공격(`insult`·`harassment`·`threat`)만 **분류한다**.
  광고는 `category=spam` 으로만 남고, 제3자 대상·작성자 자신의 괴로움·출처 없는
  소문은 `abuse_type=none` 이다. 아티스트를 깎는 허위 주장만 `harassment`(ADR-0036).
- 원본에서 다시 만들 수 있는 것은 원본 옆에 둔다. 뉴스·위키 벡터 모두 `app.db`
  안에 있다(ADR-0002, ADR-0037). 사본 컬럼은 만들지 않고 `article_id` 로 조인한다.
- 운영 화면은 랜딩 골격(히어로·균등 카드·영문 라벨)이 아니라 도구 골격으로 짠다.
  화면에 쓰는 이름은 사람이 부르는 이름이다. 내부 번호를 내보내지 않는다(ADR-0034).
- ADR은 배경/결정/대안/결과 네 조각으로 쓴다. 번호는 순서가 아니라 식별자다.
- 커밋은 주제별로 나눈다.

## 지금 남은 일

- 본문 없는 기사 수가 화면에 보이지 않는다. DB를 세어야 안다(ADR-0028)
- 루프가 도구 하나만 쓰고 멈추는 경우가 있다. `위키에 적힌 소속사가 기사에도
  나와?` 는 위키만 보고 "기사는 확인되지 않았다"로 답했다. 멈출 때를 모델이
  정한다. 루프 시스템 프롬프트를 손볼지는 Function Calling 전환과 같이 본다
- 라우팅이 문맥을 안 본다. `언제 불렀어?`는 marker가 없어 `auto` 로 간다. 재작성
  (ADR-0031)이 marker 든 문장을 만들어 대부분 가려지지만, 원인은 남아 있다
- 자해·고통 호소를 따로 모아 보는 화면이 없다. ADR-0036 으로 "악성 의심"에서는
  빠졌지만(`none`), 사람이 봐야 하는 글인 것은 맞다. 어디에 둘지 미정
- `agent-routing.json` 45문항은 전부 단일 질문이다. 멀티턴은 `question-rewrite.json`
  6문항이 따로 잰다. 두 평가셋을 합칠지는 미정
- r-025 `어제 수집 안 됐으면 다시 돌려줘` 는 수집을 돌리는 도구가 없어 루프로도
  못 한다. 평가셋에서 유일하게 점수에서 빠진 문항이다
- 루프를 LangGraph 로 옮길지 결정 — 체크포인터(중단·재개)와 사람 승인이 필요해지면.
  프록시만으로 동작하는 것은 확인했다(langgraph 1.2.18, 체크포인터 포함)
- 루프를 JSON 프로토콜에서 Function Calling 으로 바꿀지 결정(ADR-0029 정정 참고).
  평가셋을 키운 뒤 비교해서 정한다
- `analyze_wiki_change`와 `get_latest_wiki_changes`의 도구 설명을 구별되게 고치기.
  `바뀐 게 중요한지 봐줘`에 모델이 후자를 고른다(2026-11-27 평가, 3회 모두)
- `COVERAGE_MARKERS`에 `잘 돌았`류 표현 추가 검토. `이번 주 수집 잘 돌았나?`가
  coverage 대신 auto 로 간다. 다만 표현 목록을 늘리는 부담은 ADR-0006이 이미 적어뒀다
- 위키 벡터는 아직 `wiki_chunks.embedding_json` TEXT 다. 590개 93ms 라 참을 만해서
  뉴스만 BLOB 으로 옮겼다(ADR-0037). 옮기면 위키 재색인이 또 필요하다
- 뉴스 벡터가 10만 개를 넘으면 `sqlite-vec` 을 검토한다. 그때는 DB 를 옮기는 게
  아니라 `news_chunks` 에 색인을 얹는 일이다. 지금 속도(하루 41개)로 2030년쯤이고,
  아티스트를 더 붙이면 앞당겨진다
- 꺼져 있는 앱 내부 스케줄러(`app/scheduler.py`, apscheduler)를 지울지 결정
- WAL 검토 — 직렬화로 `database is locked`는 줄었지만 원인이 사라진 건 아니다
- 정기 수집이 Windows 사용자 세션에 묶여 있다(로그아웃 상태에서는 안 돈다)
