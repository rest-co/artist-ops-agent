# 시스템 아키텍처

## 1. 구성 개요

이 시스템은 단일 FastAPI 애플리케이션 안에서 뉴스 수집, YouTube 반응 분석, 문서 변경 감지·RAG와 각 웹 UI를 제공한다. 영속 상태는 SQLite에 저장하고 생성·임베딩은 로컬 Ollama에 위임한다.

```mermaid
flowchart LR
    U[사용자 브라우저] -->|HTTP| F[FastAPI]
    F --> UI[Static Dashboard]
    F --> WR[Wiki Router]
    F --> CR[Chat Router]
    F --> YR[YouTube Router]
    WR --> WS[Wiki Service]
    CR --> AG[Wiki Agent]
    AG --> WS
    AG --> RAG[RAG Service]
    WS --> SC[Wiki Scraper]
    WS --> DF[Diff Service]
    WS --> OL[Ollama Chat]
    RAG --> OE[Ollama Embed]
    RAG --> OL
    SC --> NW[namu.wiki]
    YR --> YS[YouTube Service]
    YS --> YT[YouTube Data API]
    YS --> OL
    YS --> DB
    WS --> DB[(SQLite)]
    RAG --> DB
    CR --> DB
    SCH[APScheduler] --> WS
```

독립 시각 자료: [시스템 구성도 HTML](diagrams/system-architecture.html)

## 2. 계층과 책임

| 계층 | 주요 파일 | 책임 |
|---|---|---|
| 진입점 | `app/main.py` | lifespan, DB 테이블 생성, 기본 문서 등록, 라우터·정적 파일·스케줄러 연결 |
| API | `app/routers/wiki.py`, `app/routers/agent.py`, `app/routers/news.py`, `app/routers/youtube.py` | 입력 검증, HTTP 상태 변환, 응답 조립 |
| Agent | `app/services/wiki_agent.py` | 의도 라우팅, Tool 실행, 페이지 컨텍스트 강제 |
| 수집 | `app/services/wiki_scraper.py` | HTTP 수집, HTML 정제, 문단·상세 링크 추출 |
| 문서 서비스 | `app/services/wiki_service.py` | 스냅샷·연결 문서 동기화·변경 저장 |
| 변경 비교 | `app/services/wiki_diff.py` | 문단별 added/modified/deleted 계산 |
| RAG | `app/services/wiki_rag.py` | 청킹, 임베딩, SQLite 색인, 하이브리드 검색 |
| 답변 | `app/services/wiki_chat.py` | 근거 전용 프롬프트, 인용 검증, 근거 없음 처리 |
| YouTube | `app/services/youtube_sources.py`, `youtube_service.py`, `youtube_analysis.py`, `youtube_pipeline.py` | 공개 영상·댓글 수집, ACTIVE 전환, 과거 영상 분리, 댓글 분석, 작성자 후보 집계 |
| 모델 어댑터 | `app/services/ollama.py` | Ollama chat 호출, Tool payload, 변경 분석 fallback |
| 영속성 | `app/models.py`, `app/database.py` | SQLAlchemy 모델과 세션 |
| 운영 | `app/scheduler.py` | 문서·뉴스·YouTube 수집 주기와 중복 실행 제한 |
| UI | `app/static/*` | 뉴스, YouTube 반응, 문서 트리·변경, 채팅 패널 |

## 3. 배포 구조

### 로컬 개발

```mermaid
flowchart LR
    B[Browser :8000] --> A[Uvicorn/FastAPI]
    A --> D[(data/app.db)]
    A --> O[Ollama :11434]
    A --> N[namu.wiki HTTPS]
```

### Docker

`compose.yaml`은 API 컨테이너만 실행한다. Ollama는 기본적으로 호스트의 `host.docker.internal:11434`를 사용하며 SQLite는 named volume에 보존한다.

## 4. 신뢰 경계

1. **브라우저 → FastAPI**: 인증이 없으므로 현재는 로컬 사용을 전제로 한다.
2. **FastAPI → 나무위키**: 외부 HTML은 신뢰하지 않고 허용 문맥·동일 도메인·`/w/` 경로로 링크를 제한한다.
3. **FastAPI → Ollama**: 응답 JSON과 Tool 인자를 신뢰하지 않고 파싱·인용 번호·document_id를 검증한다.
4. **FastAPI → SQLite**: 단일 프로세스·소규모 데이터 사용을 전제로 한다.

## 5. 핵심 설계 원칙

- **저장 범위 명시**: 현재 저장된 문서만 RAG 근거로 사용한다.
- **문서 독립성**: 하위 문서를 루트 텍스트에 합치지 않고 별도 스냅샷으로 저장한다.
- **깊이 제한**: 링크 그래프 확장을 깊이 1·최대 5개로 제한한다.
- **실패의 의미 보존**: 근거 없음, 미색인, timeout을 구분한다.
- **결정적 경로 우선**: 명확한 의도는 규칙 라우팅으로 처리하고 LLM은 애매한 경우에만 사용한다.
- **로컬 우선**: 유료 API 대신 로컬 Ollama와 SQLite를 사용한다.
