# Artist Operations Agent

> **공개용 사본입니다.**
> 실제 운영 중인 저장소에는 특정 아티스트의 실명과 수집된 제3자 댓글이 들어 있어
> 공개하지 않습니다. 이 사본은 다음을 바꿨습니다.
>
> | 원본 | 이 사본 |
> |---|---|
> | 아티스트 실명 | `A아티스트` / `A Artist` |
> | 실제 YouTube 댓글 50건이 든 평가셋 | 같은 경계 조건을 재현한 **합성 예시 16건** |
> | 수집된 운영 데이터(`app.db`) | 포함하지 않음 |
> | 문서 속 로컬 경로 | `C:\path\to\...` |
>
> 코드·구조·설계 기록(ADR 37건)·테스트는 원본 그대로입니다.
> 화면 캡처와 측정 수치는 실제 운영 결과이며, 캡처에서도 같은 가명 처리를 했습니다.
> 프로젝트 소개서는 [`프로젝트소개서.pdf`](프로젝트소개서.pdf) 에 있습니다.

아티스트의 공개 정보를 지속적으로 확인하고 운영자가 검토할 수 있도록 만든 FastAPI 기반 모니터링 Agent다. 현재 기본 대상은 A아티스트이며, 뉴스·YouTube·나무위키 데이터를 각각 수집하고 분석한다. 모든 판단을 사실로 확정하는 시스템이 아니라, 수집 결과·변경 근거·분석 상태·사람의 검토를 한 화면에서 확인하는 운영 도구를 목표로 한다.

> 현재 저장소에는 뉴스레터 프로젝트에서 발전한 뉴스 수집·요약·그룹핑 기능과 YouTube·나무위키 모니터링 기능이 통합되어 있다.

## 현재 제공하는 기능

### 뉴스

- 네이버 뉴스 API에서 `NEWS_KEYWORD`에 해당하는 기사 수집
- 기사 발행 시각을 기준으로 직전 KST 달력일 범위만 처리
- 기사 URL 중복 저장 방지
- 여러 CSS 선택자를 이용한 기사 본문 추출
- 설정된 LLM을 이용한 기사 요약
- 동일 이슈 기사 그룹화 및 `representative_news_id` 저장
- 임베딩 모델을 이용한 뉴스 검색용 색인(벡터는 `app.db` 의 `news_chunks`, ADR-0037)
- 뉴스 화면에서 기사·그룹·수집 상태 조회

현재 뉴스 기능은 기존 뉴스레터 프로젝트의 Naver API → 본문 추출 → LLM 요약 → 관련 기사 그룹화 흐름을 FastAPI·SQLite·Docker 환경에 통합한 형태다. 기존 프로젝트의 네이버 SMTP HTML 메일 발송과 Windows 작업 스케줄러 실행은 현재 API 애플리케이션의 핵심 실행 경로에 포함되어 있지 않다.

### YouTube

- 채널의 최신 일반 동영상과 Shorts 수집
- 현재 활성 영상과 과거 영상의 데이터 분리
- 공개 댓글 저장 및 `comment_id` 중복 방지
- 댓글의 감정·범주·위험도·악성 유형 분석
- 댓글을 많이 단 계정과 반복 악성행동 의심 계정 조회
- 공개 `authorChannelId` 기준 계정 검토
- 검토 결과를 `confirmed` 또는 `excluded`로 저장
- 일반 영상과 Shorts를 유형별로 화면에 분리
- `현재 영상 전체 확인`, `과거 영상 전체 확인` 버튼으로 각 범위의 일반 영상과 Shorts를 순차 처리

반복 악성행동 후보는 공개 채널 ID 기반의 운영 검토 후보이며, 실제 개인 신원을 추정하지 않는다.

### 나무위키

- 등록 문서의 스냅샷 저장
- 문단 단위 변경 비교: 추가·수정·삭제
- 루트 문서에서 명시적으로 연결된 상세 문서를 깊이 1까지 제한 수집
- 문서 변경의 중요도·범주·검토 필요 여부 분석
- 문서 및 하위 문서의 구조와 실제 문단 제목 표시
- 저장된 문단을 대상으로 키워드·벡터 기반 검색
- 마지막 확인 시각과 현재/이전 스냅샷 시각 분리

나무위키 내용은 공식 사실로 자동 확정하지 않는다.

### 통합 Agent 및 운영

- `/api/agent/chat`에서 뉴스·YouTube·나무위키 요청을 규칙 기반으로 라우팅
- 나무위키의 애매한 의도는 Function Calling으로 Tool 선택
- 관리자 인증이 필요한 수집·검토 작업과 읽기 전용 조회 분리
- 뉴스·YouTube·나무위키 수집 작업을 공통 단일 큐에서 순차 실행
- 작업 중 다른 수집 요청은 HTTP 409로 거부
- 서버 재시작으로 중단된 실행은 실패 상태로 복구
- 실행 시각은 내부적으로 `Asia/Seoul` 기준을 사용
- SQLite 한 파일(`app.db`)을 Docker volume에 영속화. 벡터도 같은 파일 안에 있다

## 시스템 흐름

```text
브라우저
  ├─ 메인 대시보드
  ├─ 뉴스 대시보드
  ├─ YouTube 대시보드
  └─ 나무위키 대시보드
        ↓
     FastAPI
        ├─ 공통 관리자 인증·작업 큐
        ├─ 뉴스 수집·요약·그룹화·RAG
        ├─ YouTube 수집·댓글 분석·검토
        └─ 나무위키 수집·변경 비교·RAG·Agent
        ↓
 SQLite (app.db — 원문·라벨·벡터)
        ↓
 Naver / YouTube / namu.wiki / Ollama 또는 OpenAI 호환 endpoint
```

## 기술 스택

| 영역 | 기술 |
|---|---|
| API | FastAPI, Uvicorn, Pydantic |
| 저장소 | SQLite, SQLAlchemy 2 |
| 뉴스 검색 | Naver News API, HTTPX, BeautifulSoup |
| 벡터 검색 | SQLite BLOB + NumPy 전수 비교, LangChain text splitter |
| LLM | Ollama 또는 OpenAI 호환 endpoint |
| 스케줄 | APScheduler, `Asia/Seoul` |
| 화면 | Vanilla HTML, CSS, JavaScript |
| 실행 | Docker Compose |
| 검증 | pytest |

## 디렉터리 구조

```text
app/
├─ main.py                    # FastAPI 앱, lifespan, 정적 페이지, health
├─ config.py                  # 환경변수와 LLM endpoint 설정
├─ database.py                # SQLAlchemy engine, SQLite 보정 migration
├─ models.py                  # Wiki/News/YouTube/운영 상태 모델
├─ schemas.py                 # API 요청·응답 스키마
├─ scheduler.py               # 자동 수집 스케줄
├─ timezone.py                # KST 시각 생성·변환
├─ routers/
│  ├─ news.py                 # 뉴스 조회·수집
│  ├─ news_rag.py             # 뉴스 검색
│  ├─ youtube.py              # YouTube 조회·수집·검토
│  ├─ wiki.py                 # 문서·스냅샷·변경
│  ├─ agent.py                # 통합 Agent 라우팅
│  └─ operations.py           # 관리자·알림·검토·작업 큐
├─ services/
│  ├─ collection_queue.py    # 단일 실행 큐와 재시작 복구
│  ├─ news_*.py               # 뉴스 수집·요약·그룹화·검색·RAG
│  ├─ youtube_*.py            # YouTube 소스·파이프라인·분석
│  ├─ wiki_*.py               # 위키 수집·변경·검색·Agent
│  ├─ operations.py           # 운영 상태 동기화
│  └─ admin_auth.py           # 관리자 세션
└─ static/                    # 대시보드 HTML/CSS/JavaScript

tests/                        # API·서비스·프런트 테스트
data/                         # 로컬 SQLite 데이터(저장소 제외)
Dockerfile
compose.yaml
requirements.txt
```

## 실행 방법

### 로컬 Python 실행

Windows Git Bash 기준:

```bash
python -m venv .venv
source .venv/Scripts/activate
pip install -r requirements.txt
cp .env.example .env
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### Docker 실행

`.env`를 작성한 뒤 실행한다. 실제 API Key·비밀번호는 `.env`에만 저장한다.

```bash
docker compose up -d --build
docker compose ps
curl http://127.0.0.1:8000/health
```

브라우저 주소:

```text
http://127.0.0.1:8000/
http://127.0.0.1:8000/news
http://127.0.0.1:8000/youtube
http://127.0.0.1:8000/wiki
http://127.0.0.1:8000/docs
```

Docker에서 호스트의 Ollama를 사용할 때 기본 주소는 `http://host.docker.internal:11434`다. OpenAI 호환 프록시를 사용할 경우 `.env`의 Docker 내부 base URL을 별도로 설정한다.

## 환경변수

`.env.example`이 현재 지원하는 주요 설정은 다음과 같다.

```env
DATABASE_URL=sqlite:///./data/app.db
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_MODEL=qwen3:4b
OLLAMA_EMBEDDING_MODEL=qwen3-embedding:0.6b
NEWS_KEYWORD=A아티스트
NEWS_SCHEDULER_ENABLED=true
NAVER_API_CLIENT_ID=
NAVER_API_CLIENT_SECRET=
NEWS_OLLAMA_MODEL=qwen3:8b
YOUTUBE_API_KEY=
YOUTUBE_CHANNEL_URL=https://www.youtube.com/@officialartist
YOUTUBE_SCHEDULER_ENABLED=true
YOUTUBE_OLLAMA_MODEL=qwen3:4b
ADMIN_PASSWORD=change-this-admin-password
```

`LLM_PROVIDER`는 `ollama` 또는 `openai_compatible`이다. OpenAI 호환 provider를 선택하면 `OPENAI_COMPATIBLE_BASE_URL`과 `OPENAI_COMPATIBLE_MODEL`이 필요하다. `.env`는 Git에 올리지 않는다.

## 주요 API

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/health` | 프로세스 상태 확인 |
| GET | `/news/overview` | 뉴스 실행·기사·그룹 조회 |
| POST | `/news/run` | 관리자 인증 후 뉴스 작업 등록 |
| GET | `/youtube/overview` | 현재/과거 영상 및 댓글 분석 조회 |
| POST | `/youtube/run/active` | 현재 영상 전체 작업 등록 |
| POST | `/youtube/run/historical` | 과거 영상 전체 작업 등록 |
| GET | `/wiki/overview/{document_id}` | 문서 트리·스냅샷·변경 조회 |
| POST | `/wiki/check/{document_id}` | 관리자 인증 후 문서 확인 작업 등록 |
| POST | `/api/agent/chat` | 뉴스·YouTube·위키 자연어 요청 |
| GET | `/operations/collection-queue` | 현재 작업 상태 조회 |
| POST | `/operations/admin/login` | 관리자 세션 로그인 |
| GET | `/docs` | FastAPI OpenAPI 문서 |

실제 실행 계약은 코드와 `/openapi.json`을 기준으로 확인해야 한다. 수집 endpoint는 완료 결과가 아니라 큐 작업 등록 응답을 반환한다.

## 자동 실행

`app/scheduler.py`는 `Asia/Seoul` timezone으로 APScheduler를 구성한다.

- 뉴스: 매일 00:00 KST
- YouTube: 매일 02:00 KST
- 나무위키: `WIKI_SCHEDULER_ENABLED=true`일 때 설정한 시간 간격
- YouTube 자동 실행 내부 순서: 일반 영상 현재 확인 → 일반 영상 과거 확인 → Shorts 현재 확인 → Shorts 과거 확인

자동 실행은 API의 수동 작업 큐와 별개로 동작하며, 각 실행의 예외는 로그로 기록한다.

## 검증

```bash
python -m pytest -q
```

현재 개발 과정에서 확인된 결과는 `110 passed, 1 warning`이다. 경고는 Windows 작업 디렉터리의 pytest cache 경로 권한 문제이며 테스트 실패는 아니다. 실제 Naver·YouTube·나무위키·LLM을 포함한 장시간 운영 검증은 API 자격증명과 외부 서비스 상태에 따라 별도로 확인해야 한다.

## 보안 및 운영 주의

- `.env`, `data/`, OAuth credential, API Key, token을 저장소에 올리지 않는다.
- 기본 화면은 읽기 중심이며 수집·검토 작업은 관리자 인증이 필요하다.
- 공개 `authorChannelId`를 실제 신원으로 해석하지 않는다.
- 현재 기본 배포는 단일 API 컨테이너와 호스트 포트 8000이다.
- 사설 모바일 접근이 필요하면 운영 PC와 모바일에 Tailscale을 설치하는 구성이 가장 단순하다.
- 공개 HTTPS URL·Webhook·다중 서비스 라우팅이 필요해질 때만 Cloudflare Tunnel 또는 reverse proxy를 검토한다. Caddy는 현재 필수 구성요소가 아니다.

## 알려진 한계와 다음 단계

- Alembic 기반 migration은 아직 없다.
- 스케줄 작업의 영속 이력·재시도·backoff·metrics가 제한적이다.
- 실제 외부 서비스와 LLM을 포함한 자동 E2E 평가셋이 없다.
- Agent Tool은 현재 위키 중심이며 여러 Tool을 연속 계획하는 범용 Agent는 아니다.
- 뉴스 그룹화는 현재 코드의 규칙 기반 구현을 사용하며, 원래 레거시 뉴스레터의 LLM 그룹화와 동일하지 않다.
- 다음 우선순위는 현재 변경사항을 안정 버전으로 정리하고, Docker·외부 API·재시작·Tailscale 접근을 실제 운영 PC에서 검증하는 것이다.

## 관련 문서

- [ARCHITECTURE.md](ARCHITECTURE.md)
- [DEV_LOG.md](DEV_LOG.md)
- [API 명세](docs/api.md)
- [운영 Runbook](docs/runbook.md)
- [알려진 한계와 로드맵](docs/known-limitations-and-roadmap.md)
