# ARCHITECTURE

이 문서는 현재 `app/` 소스와 실행 설정을 기준으로 작성했다. 과거 뉴스레터 프로젝트의 구조는 현재 서비스와 다르므로, 레거시 흐름과 현재 구현을 구분한다.

## 1. 시스템 개요

```mermaid
flowchart LR
    B[Browser dashboards] --> API[FastAPI app]
    API --> Q[Single collection queue]
    API --> AG[Unified Agent router]
    Q --> N[News pipeline]
    Q --> Y[YouTube pipeline]
    Q --> W[Wiki service]
    N --> DB[(SQLite)]
    Y --> DB
    W --> DB
    N --> C[(News embeddings in SQLite)]
    W --> C2[(Wiki embeddings in SQLite)]
    N --> NAVER[Naver News API]
    Y --> YT[YouTube Data API]
    W --> NAMU[namu.wiki]
    N --> LLM[Ollama/OpenAI-compatible LLM]
    Y --> LLM
    W --> LLM
```

현재 배포 단위는 하나의 `api` Docker 컨테이너다. 컨테이너는 포트 8000에서 FastAPI와 정적 대시보드를 함께 제공하며 SQLite 데이터는 `wiki-data` volume에 보존한다.

## 2. 애플리케이션 시작 흐름

```mermaid
sequenceDiagram
    participant U as Uvicorn
    participant A as app.main lifespan
    participant DB as SQLite
    participant S as APScheduler
    participant W as collection queue

    U->>A: 앱 시작
    A->>DB: create_all 및 SQLite 보정 migration
    A->>W: running 뉴스/YouTube 실행을 failed로 복구
    A->>DB: A아티스트 기본 WikiDocument 보장
    A->>S: 활성화된 scheduler 등록 및 시작
    U-->>A: 요청 처리
    A->>S: 종료 시 scheduler shutdown
```

`app.main`은 router들을 등록하고 `/`, `/news`, `/youtube`, `/wiki` 정적 페이지와 `/health`를 제공한다. 앱 설명의 초기 MVP 문구와 달리 실제 router는 뉴스·YouTube·Agent·운영 기능까지 포함한다.

## 3. 라우터와 책임

| 라우터 | 주요 책임 |
|---|---|
| `routers/news.py` | 뉴스 overview, 관리자 수집 등록 |
| `routers/news_rag.py` | 저장된 뉴스 검색·질의 |
| `routers/youtube.py` | 영상·댓글 overview, 현재/과거 수집 등록, 계정 검토 |
| `routers/wiki.py` | 문서 등록, overview, 확인 등록, 수동 snapshot, 변경 조회 |
| `services/wiki_service.py` | 위키 snapshot 저장·변경 비교·상세 링크 동기화 |
| `routers/agent.py` | 자연어 요청의 news/youtube/wiki 라우팅 |
| `routers/operations.py` | 관리자 인증, queue, alerts, reviews, weekly plan |

변경 작업은 `require_admin` dependency를 사용한다. 읽기 endpoint는 기본적으로 인증 없이 제공되며, 화면에서 관리자 상태에 따라 수집 버튼을 표시한다.

## 4. 공통 수집 큐

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running
    running --> completed
    running --> failed
    queued --> failed
```

`services/collection_queue.py`는 프로세스 내부 `Queue`와 daemon worker를 사용한다.

1. router가 `enqueue()`를 호출한다.
2. 이미 `queued` 또는 `running` 작업이 있으면 HTTP 409를 반환한다.
3. 작업은 `queued` 상태로 저장되고 위치와 job ID를 반환한다.
4. worker가 하나씩 실행하고 KST 시각을 기록한다.
5. 예외는 작업 `failed`와 오류 문자열로 남긴다.
6. 서버 시작 때 DB의 이전 `running` 뉴스·YouTube 실행은 서버 재시작 중단으로 실패 처리한다.

이 큐는 영속 작업 큐가 아니다. 메모리의 queue job 자체는 서버 재시작 후 복원하지 않고, DB 실행 기록만 stale 상태로 정리한다.

## 5. 뉴스 데이터 흐름

```mermaid
flowchart TD
    R[POST /news/run or daily scheduler] --> P[execute_news_run]
    P --> W[previous_day_window: previous KST calendar day]
    W --> N[search_naver_news]
    N --> F[pubDate range filter]
    F --> D[(NewsRun/NewsArticle)]
    D --> C[fetch_article_body]
    C --> S[summarize_news_article]
    S --> D
    D --> G[assign_representative_articles]
    G --> D
    D --> E[index_news_rag_after_collection]
    E --> CH[(news_chunks)]
```

현재 뉴스의 실제 구현은 레거시 뉴스레터와 다르다.

- 외부 검색은 `news_sources.search_naver_news`가 담당한다.
- 네이버 최신순 응답의 `pubDate`를 비교해 `[start_at, end_at)` KST 범위만 반환한다.
- 오래된 결과를 만나면 페이지 순회를 중단한다.
- `NewsArticle.link`를 기준으로 중복을 건너뛴다.
- 본문이 있으면 LLM 요약을 저장한다. 본문이 없으면 요약을 시도하지 않는다.
- 현재 뉴스 그룹화는 LLM 그룹화 결과를 ID 검증한 뒤 저장하고, LLM 결과가 실패하거나 유효하지 않으면 제목·설명 token 기반 규칙 그룹화를 fallback으로 사용한다. 레거시와 현재의 차이는 `DEV_LOG.md`와 ADR-0007을 함께 참조한다.
- 완료 후 해당 run의 기사 chunk를 다시 색인하고, 예전에 색인이 끊겨 벡터가 없는 기사도 함께 집는다(ADR-0037).

`NewsRun`은 검색 범위, 상태, 발견·저장·요약 건수, 오류, 시작·완료 시각을 저장한다. 기사에는 원문 URL, 발행 시각, body, content, 대표 뉴스 ID가 저장된다.

## 6. 뉴스 RAG와 통합 Agent

뉴스 기사는 제목·요약·본문을 조합해 `RecursiveCharacterTextSplitter`로 chunk화한다. 기본 chunk 크기는 1200, overlap은 150이다. embedding은 설정된 Ollama embedding endpoint를 사용하고 `app.db`의 `news_chunks` 테이블에 float32 BLOB으로 저장한다. 조각에는 `article_id`와 `chunk_index`만 함께 둔다. 제목·링크·발행일은 `article_id`로 조인해 가져온다 — 사본을 두면 원본과 어긋나기 때문이다(ADR-0037).

`routers/agent.py`의 `_route()`는 다음과 같이 단순 라우팅한다.

```text
coverage 질문 → coverage count
YouTube/영상/댓글/악성 의심 → youtube
나무위키/위키/문서/스냅샷/문단 → wiki
뉴스/기사/보도/언론 → news
그 외 → auto: 나무위키 검색 후 근거가 없으면 뉴스 검색
```

뉴스 route는 `news_chunks` 전수 비교(제곱 L2)와 LLM 답변을 사용하고, YouTube route는 현재 active 영상의 저장 댓글 집계를 조회한다. 위키 route는 `wiki_agent.run_agent_chat`으로 전달한다.

위키 Agent는 명시적 표현을 규칙으로 먼저 처리하고, 애매한 요청에만 Function Calling을 사용한다. 현재 제공 Tool은 `get_latest_wiki_changes`, `check_wiki_changes`, `search_wiki_document`, `analyze_wiki_change`다. 현재는 첫 Tool call 중심이며 범용 multi-step Agent 실행기로 문서화하지 않는다.

## 7. YouTube 데이터 흐름

```mermaid
flowchart TD
    A[active scope] --> V[list_video_details]
    H[historical scope] --> C[resolve_channel + comments]
    V --> S[sync_active_video]
    C --> X[sync_historical_comments]
    S --> DB[(Videos/Metrics/Comments/Authors/Runs)]
    X --> DB
    DB --> L[analyze_comment_batch]
    L --> DB
```

`youtube_pipeline.py`는 설정에서 LLM endpoint와 모델을 선택하고 `youtube_service.py`의 수집 함수를 호출한다.

- 현재 수집은 최신 영상을 활성 상태로 지정하고 댓글을 분석한다.
- 과거 수집은 활성 영상 댓글을 제외한 과거 활동과 통계 snapshot을 처리한다.
- `video`와 `shorts`는 저장·화면에서 분리한다.
- 수동 전체 버튼은 각각 `active` 또는 `historical` 범위에서 일반 영상과 Shorts를 순차 처리한다.
- 자동 YouTube 작업은 각 format에 대해 현재 확인 후 과거 확인을 실행한다.
- 댓글 작성자 분석은 공개 channel ID를 기준으로 한다.
- 사람의 검토 결정은 `ReviewTask`와 `YouTubeCommentAuthor.review_status`에 저장된다.

## 8. 나무위키 데이터 흐름

```mermaid
flowchart TD
    R[POST /wiki/check/id] --> Q[queue]
    Q --> F[fetch_wiki_document]
    F --> N[normalize + SHA-256]
    N --> P[previous snapshot lookup]
    P --> C{same hash?}
    C -->|yes| T[last_checked_at update]
    C -->|no| S[new WikiSnapshot]
    S --> D[compare_sections]
    D --> L[analyze_changes]
    L --> CH[WikiChange]
    S --> I[index latest snapshot]
    I --> E[WikiChunk embeddings]
```

루트 문서의 명시적 상세 링크는 같은 호스트의 제한된 depth 1 관계로 저장하며 부모당 최대 10개를 처리한다. `WikiDocument.last_checked_at`은 실제 확인 시각이고, snapshot의 `collected_at`은 저장된 내용의 시각이다. 내용이 같으면 새 snapshot을 만들지 않고 확인 시각만 갱신한다.

## 9. 데이터 모델

핵심 그룹은 다음과 같다.

- Wiki: `WikiDocument`, `WikiDocumentLink`, `WikiSnapshot`, `WikiChange`, `WikiChunk`
- News: `NewsRun`, `NewsArticle`
- YouTube: `YouTubeVideo`, `YouTubeVideoMetric`, `YouTubeComment`, `YouTubeCommentAuthor`, `YouTubeCollectionRun`, `ReviewTask`
- Operations: `AgentAlert`, `ChatMessage` 및 운영 상태 모델

모델 timestamp의 기본 생성기는 `app.timezone.now_kst()`를 사용한다. 외부 YouTube/Naver 원본 발행 시각은 원본 timestamp 의미를 보존한다.

## 10. 자동 스케줄

`BackgroundScheduler(timezone="Asia/Seoul")`가 다음 job을 등록한다.

| 작업 | 조건 | 실행 |
|---|---|---|
| Wiki | `WIKI_SCHEDULER_ENABLED=true` | 설정한 interval |
| News | `NEWS_SCHEDULER_ENABLED=true` | 매일 00:00 KST |
| YouTube | `YOUTUBE_SCHEDULER_ENABLED=true` | 매일 02:00 KST |

각 job은 `max_instances=1`, `coalesce=True`를 사용한다. 스케줄러는 프로세스 내부 background scheduler이며, 별도 worker 컨테이너가 아니다.

## 11. 배포 구조

```mermaid
flowchart LR
    Host[Windows host] --> Docker[Docker Compose]
    Docker --> API[api:8000]
    API --> Vol[(wiki-data volume)]
    API --> Ollama[host.docker.internal Ollama or compatible endpoint]
    Phone[Private client] -. optional Tailscale .-> Host
```

현재 구성에는 Caddy와 Cloudflare Tunnel이 없다. 단일 API를 개인적으로 접근할 때는 Docker + Tailscale을 최소 구성으로 사용할 수 있다. 공개 HTTPS URL·Webhook·다중 서비스 라우팅이 필요해질 때만 Cloudflare Tunnel 또는 reverse proxy를 검토한다.

## 12. 오류와 한계

- 외부 API 자격 증명 없음: 수집을 시작하지 않거나 503
- 외부 HTTP·LLM 오류: 해당 run/job 실패와 오류 메시지 기록
- LLM 분석 결과는 서비스별 fallback 또는 오류 정책을 따른다.
- 서버 재시작 중이던 DB 실행은 `failed`로 정리한다.
- 현재 queue는 프로세스 메모리 기반이므로 재시작 후 queued job을 복원하지 않는다.
- 실제 외부 서비스와 장시간 실행을 포함하는 E2E는 자격 증명·환경에 따라 별도 검증이 필요하다.
