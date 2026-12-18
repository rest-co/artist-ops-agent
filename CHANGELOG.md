# Changelog

이 프로젝트의 주요 변경사항을 기록한다. 형식은 [Keep a Changelog](https://keepachangelog.com/ko/1.1.0/)를 참고한다.

## [Unreleased]

> 0.2.0 이후 8월 한 달의 변경은 아직 이 파일에 정리되지 않았다. 그 기간의 결정은 `docs/adr/`에, 사건은 `docs/retrospectives/`에 남아 있다.

### Added

- `scripts/backfill_article_bodies.py` — 본문·요약이 빈 기사를 저장된 링크에서 다시
  받아 채우고, 바뀐 기사의 벡터를 다시 만든다. 네이버 API 를 다시 부르지 않는다.
  수집 창을 통째로 다시 돌리면 실행 기록이 덮어쓰이고 그룹화·메일까지 걸리는데,
  채워야 하는 것은 본문·요약·벡터뿐이다
- 기사 본문 수집의 전송 오류 재시도(`FETCH_ATTEMPTS = 3`). stoo.com 이 다섯 번에
  한 번꼴로 응답 도중 연결을 끊는다. 상태 코드(404·403)는 다시 물어도 그대로라
  재시도하지 않는다
- OpenAI 호환 provider의 일시적 실패(5xx·429·timeout) 재시도 (ADR-0026)
- 뉴스 화면에 `started_at` 기준 "중단됨" 표시
- YouTube 화면에 마지막 댓글 수집 시각 표시
- 기사 본문 선택자 `.news_con` 추가 (어패럴뉴스 등 본문을 못 읽던 매체)
- 수집 래퍼에 이름 있는 잠금(mutex). 밀린 작업이 한꺼번에 깨어나도 차례로 돈다 (ADR-0027)
- 라우팅 평가셋을 25 → 45문항으로. 규칙 marker를 피해 모델이 도구를 고르게 하는
  위키 질문 6개를 넣어, 전에는 재지 못했던 모델 경로 정답률을 측정한다
- 평가 실행기가 규칙 경로와 모델 경로를 나눠 집계한다. 규칙이 맞힌 것이 모델
  점수로 읽히지 않게 한다
- 대화 창의 멀티턴. 직전 3턴을 읽어 후속 질문을 혼자 읽어도 되는 문장으로 다시
  쓴 뒤 검색한다 (ADR-0031). `언제 불렀어?`가 앞 대화의 곡 이름을 채워서 검색된다
- 질문 재작성 평가셋 6문항 (`evaluation/datasets/question-rewrite.json`)
- 수집 래퍼가 컨테이너에 명령이 닿는지 확인한다(`docker exec <컨테이너> true`, 30초).
  엔진 확인(`docker ps`)은 읽기 전용이라 엔진이 반쯤 죽어도 통과한다
- 수집 래퍼의 수집 단계에 시간 제한(`-RunTimeoutSeconds`, 기본 1시간)
- `scripts/check-wrapper-timeout.ps1` — 래퍼 문법과 시간 끊기를 Docker 없이 확인한다
- 수집 래퍼가 응답 없는 OAuth 프록시를 끊고 다시 올린다(`-ProxyTimeoutSeconds`,
  기본 300). 포트 10531 을 듣는 프로세스만 끊는다. 12-03 에 프록시가 떠 있는 채로
  응답만 못 해 수집이 빠졌다
- 악성 댓글 판정 평가셋 50문항 (`evaluation/datasets/youtube-abuse.json`). 실제로
  쌓인 라벨에서 뽑고 정답은 사람이 정했다. `run_eval.py` 가 같이 채점한다
- `test_home_markup_keeps_every_element_the_script_writes_to` — `home.js` 가 쓰는
  `$("#...")` 를 전부 긁어 `home.html` 에 그 `id` 가 있는지 본다. 골격을 다시 짤 때
  id 하나가 빠지면 화면이 조용히 `—` 로만 남는다
- `scripts/reclassify_comments.py` — 저장된 댓글을 현재 프롬프트로 다시 분류하고
  계정 집계·검토 상태를 댓글 전체에서 다시 센다. 프롬프트를 고쳐도 이미 쌓인 라벨은
  그대로 남아, 화면에는 옛 기준으로 걸린 계정이 계속 보였다 (ADR-0035). `--dry-run`
  은 쓰지 않고 세고, `--recount-only` 는 다시 분류하지 않고 집계만 다시 센다.
  12-14 에 124건을 돌려 89건이 풀렸고 후보 계정이 107 → 27명이 됐다
- `test_spam_is_not_counted_as_abuse_against_the_artist` — 스팸 댓글만 단 계정이
  `suspected_abusive_count` 0, `review_status` `normal` 로 남는지 본다
- `test_pages_are_not_served_from_the_browser_cache_without_asking` — 네 페이지가
  `Cache-Control: no-cache` 를 달고 나가는지 본다
- `test_comment_analysis_keeps_only_attacks_on_the_artist` — 프롬프트에서 뺀
  `spam`·`misinformation_suspected` 를 모델이 내놓아도 `none` 으로 저장되는지 본다

### Changed

- 뉴스 벡터를 chromadb 에서 `app.db` 의 `news_chunks` 테이블로 옮겼다 (ADR-0037).
  기사 원본은 `app.db` 에, 거기서 뽑은 벡터만 별도 DB 에 있던 구조를 합쳤다.
  벡터는 float32 BLOB 이다 — 위키처럼 JSON 문자열로 두면 6,404개 파싱에 978ms 가
  들고, BLOB 은 1ms 다. 검색은 전수 비교이고 거리는 chroma 기본값과 같은 제곱 L2 라
  정렬 기준이 바뀌지 않는다. 6,404개를 모두 재는 데 13ms 다.
- 뉴스 색인이 수집 단위(`run_id`)가 아니라 "벡터 없는 기사" 기준으로 돈다
  (ADR-0037). 색인이 중간에 끊긴 기사를 다음 호출이 스스로 줍는다. 수집 뒤에는
  이번 run 의 조각을 지우고 색인을 불러, 끝난 run 의 본문·요약이 나중에 채워지는
  경우도 반영한다.
- `news_chunks` 에 `embedding_model` 을 기록하고, 검색도 이걸로 거른다. 임베딩
  모델을 바꾸면 그 기사가 "벡터 없음"으로 취급돼 다시 만들어지고, 다시 만드는 동안
  섞여 있는 옛 모델 벡터는 검색에서 빠진다. chroma 에서는 어떤 모델로 만든 벡터인지
  기록조차 없었다.

- 악성 유형이 `none`·`insult`·`harassment`·`threat` 네 가지가 됐다 (ADR-0036).
  `spam`·`privacy`·`misinformation_suspected` 를 프롬프트에서 뺐다. 집계에서만 빼고
  라벨은 남기기로 했던 것을(ADR-0035) 하루 만에 뒤집은 것인데, 쌓인 라벨을 다시
  매겨 보니 비공격 라벨이 7건뿐이라 프롬프트가 일곱 가지를 구분하는 값을 하지
  못했다. 광고는 `category=spam` 으로만 남는다. 대신 "아티스트를 깎아내리는 허위
  주장은 `harassment`" 를 넣었다. 유형만 없애면 진짜 비방이 `none` 으로 샌다.
  파서는 모델이 옛 유형을 내놓으면 받아만 두고 `none` 으로 눕힌다. 거절하면 배치가
  통째로 실패하고 수집이 멈춘다. 35건을 다시 돌려 25건이 남았고 후보 계정이
  27 → 24명이 됐다. 비공격 7건 중 1건은 `harassment` 로 올라왔다. 평가셋 50문항
  두 회차에서 과검출은 9건 그대로, 놓친 것은 1건(집단에 빗댄 조롱)이다
- "악성 의심"을 세는 조건이 `abuse_type != "none"` 에서 공격 유형 셋
  (`insult`·`harassment`·`threat`)으로 좁혀졌다. 같은 칸에 있던 `spam`·`privacy`·
  `misinformation_suspected` 는 아티스트를 향한 공격이 아닌데 계정을 "반복 악성행동
  계정 후보"로 올리고 있었다. 크리스마스 이모지와 `Pertamax` 가 사람 이름을 올렸다.
  댓글 한 건의 라벨은 그대로 붙인다. 집계에서만 뺀다 (ADR-0035)
- YouTube 화면의 "과거 영상의 새로운 활동"을 6개씩 끊어 번호로 넘긴다. 180개를
  한 번에 그려 화면이 끝없이 길어졌다. 3열 그리드라 6개면 두 줄이 꽉 찬다.
  쪽이 30개까지 가므로 번호는 현재 쪽 둘레
  ±2 와 처음·끝만 찍고 사이는 `…` 로 접는다. 오른쪽에 `180개 중 1–6` 를 같이 쓴다.
  "더보기"로 이어 붙이는 방식은 끝까지 보려면 29번을 눌러야 해서 쓰지 않았다
- 과거 영상 목록의 유형 제목을 없앴다. 탭이 이미 유형을 고르는데 같은 말을 또
  적으면서 그 제목이 3열 그리드의 칸 하나를 차지하고 있었다
- 운영 화면의 골격을 랜딩페이지 틀에서 도구 틀로 바꿨다 (ADR-0034). 히어로를 없애고
  얇은 제목 줄로, 메인의 균등 카드 3개를 행 목록(`.monitor-rows`)으로, 영문 대문자
  라벨 23개를 한국어 제목으로 바꿨다. `main` 여백 76/110 → 34/72. 화면에 새어나오던
  `Agent 1 · 뉴스` 는 `뉴스`, `Agent 3 · 문서` 는 `나무위키` 가 됐다. 색 토큰과
  글꼴은 그대로다. 문제가 거기가 아니었다
- 악성 댓글 기준을 "아티스트를 향한 모욕·괴롭힘·협박"으로 정하고 프롬프트에
  경계 예시를 넣었다 (ADR-0033). 과검출 23 → 9건, 놓치는 것 없음. `ㅋㅋ` 가 붙은
  농담, 제3자 대상, 작성자 자신의 괴로움 호소가 더는 "악성 의심"으로 올라오지
  않는다. 이미 쌓인 라벨은 다시 분류하지 않았다
- 두 영역을 함께 묻는 질문을 대화 창에서 루프로 보낸다 (ADR-0032). 영역 marker가
  둘 이상 걸리면 `_route`가 `loop`을 돌려준다. 루프는 10월부터 있었지만
  `/api/agent/loop` 에만 붙어 있어 화면에서 쓰이지 않았다. 단일 영역 질문은
  규칙 경로 그대로다
- 평가셋의 `multi` 세 문항(r-023, r-024, r-045)을 `expected_area: "loop"`으로
  바꾸고 실행기의 `OUT_OF_SCOPE`에서 뺐다. 재는 범위가 41 → 44문항이 됐다
- 뉴스 메일을 별도 시각이 아니라 수집 직후에 발송 (ADR-0018)
- 뉴스 overview의 저장·요약 건수를 실행 카운터가 아닌 저장된 행에서 계산
- SQLite 연결의 잠금 대기 시간 5초 → 30초 (ADR-0027)
- 세 시간 넘게 `running`인 실행은 다음 수집 시도가 실패로 넘긴다 (ADR-0027)

### Removed

- `chromadb` 의존성 (ADR-0037). kubernetes(119MB)·onnxruntime(63MB)·
  chromadb_rust_bindings(52MB)·grpc(18MB) 가 함께 빠졌다. 이미지 913MB → 464MB,
  pip 패키지 107 → 52개다. `langchain-core` 와
  `langchain-text-splitters` 는 남겼다 — 합쳐 6MB 뿐이라 청크 분할기를 직접 짜서
  얻을 것이 없다. `numpy` 는 chromadb 가 끌고 오던 것이라 직접 명시했다.
- 설정 `news_chroma_path`·`news_chroma_collection`.
- chroma 에 들어가던 조각 본문(`documents`, 490만 글자)과 제목·링크 메타데이터.
  `app.db` 의 사본이었고 검색은 한 번도 읽지 않았다. 실제로 쓰던 것은
  `article_id` 와 `chunk_index` 뿐이다.

- 패널의 반투명 배경(`rgba(251, 250, 246, .84)`)과 55px 번지는 그림자. 둘 다
  지운 배경 그라데이션을 비쳐 보이게 하려던 것이다. 배경이 단색이 된 뒤로는
  패널 둘레만 뿌옇게 만들어, 배경에 그라데이션이 깔린 것처럼 보였다. 떠 있는
  요소(대화 서랍·수집 대기열)의 그림자는 남겼다. 그건 실제로 떠 있다
- 댓글 분석 프롬프트 맨 앞의 `/no_think`. Qwen3 지시어인데 `LLM_PROVIDER` 가
  `openai_compatible` 로 바뀐 뒤로는 프록시의 GPT 모델에게 그냥 글자였다
- 화면의 장식: 배경 연두색 번짐(radial-gradient), 안내 박스의 테두리와 동그라미 `i`,
  플로팅 버튼의 알약 모양·발광 그림자·`✦`, 쓰는 곳이 없어진 `h1` 규칙
- 쓰지 않게 된 CSS: `.home-agent-grid`, `.home-agent-card`, `.home-metrics`,
  `.monitor-card`, `.home-detail`, `.home-agent-link`, `.home-hero`

### Fixed

- 본문과 요약이 빈 채 굳어 있던 기사 18건. 수집 당시 전송이 끊긴 것들이고 13개
  수집 창에 흩어져 있었다. `news_service` 에 빈 본문을 다시 받는 분기가 있지만 같은
  날짜 창을 다시 모을 때만 돌고, 정기 수집은 어제치만 모아서 지난 날짜는 다시 오지
  않았다. 전부 채우고 벡터도 다시 만들었다(본문없음 0건, 요약없음 0건)
- 날짜가 든 뉴스 질문이 전부 500 으로 떨어지던 문제 (ADR-0037). `어제 뉴스 뭐
  있었어?`·`2026년 11월 20일 뉴스 알려줘` 가 채팅 화면과 `/api/news-rag/search`
  양쪽에서 `Expected operand value to be an int or a float for operator $gte` 로
  실패했다. chromadb 1.5.9 가 `$gte` 에 숫자만 받는데 코드는 ISO 문자열을 넘기고
  있었다. SQL `WHERE published_at` 으로 옮기면서 함께 고쳐졌다.
- 색인이 끊겨 검색에서 사라져 있던 기사 48건 (ADR-0037). `app.db` 에는 있는데
  chroma 에는 없는 상태로, 118번 수집 중 3번(run 20·65·101)에서 임베딩이 중간에
  멈춘 자국이었다. 아티스트가 언급된 기사도 있었다. 두 DB 를 각각 열어 집합 연산을
  하기 전에는 알아챌 방법이 없었다.
- 뉴스 검색의 리콜 누락. chroma 의 HNSW 는 근사 색인이라 더 가까운 조각을 놓쳤다.
  `논란이 있었어?` 에서 id=1982(거리 1.3305)가 chroma 가 3위로 올린
  id=712(1.3446)보다 가까운데 상위 30조각에 없었다. 전수 비교로 바뀌며 해소됐다.

- 화면을 고쳐도 브라우저가 옛 화면을 계속 보여주던 문제. 네 개 페이지 HTML 에
  캐시 지시가 하나도 없어 브라우저가 임의로 옛 HTML 을 꺼내 썼다. 그 HTML 이
  옛 `styles.css?v=` 를 가리키므로 CSS 버전을 올려도 소용이 없었다. 12-14 에
  뉴스 화면만 12-14 이전 모습(`Agent 1 · 뉴스` 라벨, 지운 배경 그라데이션)으로
  남아 있었다. 페이지 응답에 `Cache-Control: no-cache` 를 붙였다. ETag 가 있어
  내용이 그대로면 304 로 끝난다
- `tbs.seoul.kr` 본문을 못 읽던 문제. 본문이 `ul > li` 에 있는데 기존 선택자는
  div 만 보고, 레이아웃 div 가 class 없이 id 를 써서 generic fallback 도 걸리지
  않았다. `.sub2-text1` 추가. 10,500자가 들어온다
- 완료된 날짜를 다시 수집해도 본문 없는 기사가 재시도되지 않던 문제. 실행 단위
  관문이 `body IS NOT NULL AND summary IS NULL`만 세서, 본문이 아예 없는 기사는
  0으로 읽히고 기사 단위 재시도 경로에 닿지 못했다. ADR-0019에 적힌 기준대로
  `NULL`과 빈 문자열을 모두 센다. 11-28 시점에 2,225건 중 16건이 이 상태였다
- 홈·뉴스 화면이 `conversation_id`를 보내지 않아 대화가 이어지지 않던 문제.
  위키 화면만 보내고 있었다
- 수집 래퍼의 Docker 자동 복구가 한 번도 돌지 않던 문제. `$ErrorActionPreference = "Stop"`
  때문에 `docker ps`가 오류를 출력하는 순간 스크립트가 로그 없이 끝났다. 2026-08-29부터
  뉴스 수집이 이렇게 9번 죽었고, 09-22에는 메일이 나가지 않았다
- 엔진이 오류 없이 멈춘 경우 래퍼의 Docker 확인이 끝없이 기다리던 문제. 15초 제한을 둔다
- 래퍼가 멈춘 수집을 영원히 기다리던 문제. 2026-11-28 00:00 실행이 47분을 아무 로그
  없이 기다린 뒤 `exit=-1`로 끝나 그날 메일이 빠졌다. 엔진 확인은 `docker ps`만 봐서
  통과했고, 수집 단계의 `-Wait`에는 제한이 없었다
  (`docs/retrospectives/wrapper-waited-47-minutes-without-saying-anything.md`)
- 긴 기사의 뉴스 색인이 Ollama timeout으로 멈추던 문제. 조각을 4개씩 나눠 보낸다.
  뉴스 전용 임베딩 코드는 지우고 위키의 `embed_texts`를 재사용한다
- 색인 실패가 뉴스 메일까지 막던 문제. 메일을 색인보다 먼저 보낸다. 색인 실패는
  여전히 작업 실패로 남는다
- 기사 한 건의 네트워크 오류가 수집 전체를 멈추던 문제. 그 기사만 건너뛰고 경고를
  남긴다 (ADR-0028). 316건짜리 날에 한 번 돌릴 때마다 한 건씩만 전진하던 상태였다
- EUC-KR인데 응답 헤더에 charset이 없는 매체의 본문이 깨져 버려지던 문제. 바이트를
  넘겨 `meta charset`으로 해독한다. 본문 없던 54건 중 44건 복구
- 채널이 Shorts만 올린 기간에 YouTube 수집이 실패로 끝나던 문제. 최근 업로드에 해당
  형식이 없으면 이유를 남기고 건너뛴다. 데이터 부재는 장애가 아니다(ADR-0005)
- 래퍼의 프록시 확인이 `/v1/models`만 봐서, 뜨는 중인 프록시를 준비됨으로 판단하던
  문제. 실제로 쓰는 `/v1/chat/completions`로 한 번 물어본다 (2026-10-25 실패 원인)
- 로컬 Ollama 경로(채팅·임베딩)에 재시도가 없던 문제. 프록시 경로와 같은 기준으로
  최대 3번 다시 건다 (ADR-0026 확장)
- 연결 실패와 느린 생성이 같은 timeout을 쓰던 문제. 연결 5초로 분리해 프록시가
  죽었을 때 즉시 드러나게 한다

### Added

- 도구 결과를 다시 모델에 넣는 에이전트 루프 `app/services/agent_loop.py` 와
  새 경로 `POST /api/agent/loop`. 두 영역을 엮는 질문에 답한다. 기존
  `/api/agent/chat` 과 수집 경로는 그대로 둔다 (ADR-0029)
- 라우팅 평가 실행기 `scripts/run_eval.py` 와 고정 질문 25개
  (`evaluation/datasets/agent-routing.json`). 영역 라우팅·도구 선택을 채점하고
  여러 번 돌려 편차를 본다. 기준선은 `docs/testing-and-evaluation.md` 에 있다

### Removed

- 옛 채팅 입구 `POST /chat`, `GET /chat/history`. 화면은 `/api/agent/chat`만 쓴다
- "문근영과 함께 나오는 프로그램은 …야"로 고정된 뉴스 답변. 누구를 물어도 같은 문장으로 답했다
- 호출되지 않던 코드: `_run_youtube_scope`, `_source_citations`, 스케줄러의 YouTube 개별 수집 함수 2개
- 테스트만 부르던 `extract_keyword_stats`와 `KeywordStat`
- 쓰지 않는 import 정리 (`routers/news.py`, `routers/youtube.py`, `youtube_analysis.py`)

### Planned

- Alembic 마이그레이션
- 구조화된 오류 코드와 스케줄 작업 이력
- 고정 평가셋 자동 실행기
- URL allowlist와 인증

## [0.2.0] - 2026-08-03

### Added

- 명시적 상세 문서 링크 깊이 1 수집
- `wiki_document_links` 부모–자식 관계
- 연결 문서 독립 스냅샷과 RAG 검색
- 문서·하위 문서·문단 제목 트리 UI
- 변경 및 RAG 근거의 출처 문서명
- 요구사항, 아키텍처, Agent/RAG, 데이터 모델, API, 평가·운영 문서
- ADR, 실험, 문제 해결 회고

### Changed

- 루트 RAG 검색 범위를 직접 연결된 하위 문서까지 확장
- 생성형 문서 요약을 실제 문서 구조 트리로 대체

## [0.1.0] - 2026-08-02

### Added

- 나무위키 문단 스냅샷과 변경 감지
- Ollama 변경 분석과 fallback
- `qwen3-embedding:0.6b` 문단 임베딩
- 키워드·벡터 하이브리드 RAG
- 근거 전용 답변과 인용 검증
- 채팅·Tool 실행 이력 저장
- FastAPI 대시보드와 채팅 패널
- APScheduler 저빈도 확인

### Fixed

- Qwen3 Tool 선택의 장시간 reasoning과 논란 질문 오분류
- Ollama timeout을 문서 근거 없음으로 잘못 표시하는 문제
- 직접 질문 `/wiki/ask`에서 Ollama timeout이 500으로 반환되던 문제
- 사이트 공통 보일러플레이트가 검색되는 문제
- 실제 문단 뒤 footer 문구 때문에 청크 전체가 검색에서 제외되던 문제
