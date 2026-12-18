# 운영 Runbook

## 1. 시작 전 확인

```bash
ollama list
curl http://127.0.0.1:11434/api/tags
```

필요 모델:

```bash
ollama pull qwen3:4b
ollama pull qwen3-embedding:0.6b
```

## 2. 로컬 실행

Windows Git Bash 기준:

```bash
python -m venv .venv
source .venv/Scripts/activate
pip install -r requirements-dev.txt
cp .env.example .env
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

확인:

```bash
curl http://127.0.0.1:8000/health
```

- 대시보드: `http://127.0.0.1:8000/`
- Swagger: `http://127.0.0.1:8000/docs`

## 3. 최초 수집과 재확인

```bash
curl -X POST http://127.0.0.1:8000/wiki/check/1
```

첫 실행은 기준 스냅샷을 만들고 루트의 명시적 상세 링크를 최대 5개까지 수집한다.

## 4. 테스트

```bash
python -m pytest -q
node --check app/static/app.js
```

## 5. 주요 상태 확인

```bash
curl http://127.0.0.1:8000/wiki/documents
curl http://127.0.0.1:8000/wiki/overview/1
curl http://127.0.0.1:8000/wiki/changes
```

## 6. 장애 대응

### 문서 구조가 비어 있음

1. `/wiki/overview/1`에 `document_tree`가 있는지 확인한다.
2. 없다면 실행 중 서버가 수정 전 코드인지 확인하고 Uvicorn을 재시작한다.
3. `POST /wiki/check/1`을 실행해 상세 링크를 다시 수집한다.
4. 브라우저에서 `Ctrl+F5`로 강력 새로고침한다.

### Ollama timeout

1. `ollama ps`와 `/api/tags`를 확인한다.
2. 모델명이 `.env`와 일치하는지 확인한다.
3. 다른 모델 작업이 자원을 점유하는지 확인한다.
4. 근거 없음으로 오인하지 말고 HTTP 502 detail을 기록한다.

### 포트 8000 충돌

```bash
netstat -ano | grep ':8000'
```

추적 중인 Uvicorn 프로세스를 종료하거나 다른 포트를 사용한다.

### DB 백업

서버를 중지한 뒤 `data/app.db`를 복사한다. SQLite WAL을 사용하도록 변경한 경우 `-wal`, `-shm` 파일도 함께 취급해야 한다.

### 스키마 변경

현재 Alembic이 없다. `create_all`은 기존 컬럼을 변경하지 않으므로 다음 순서를 지킨다.

1. DB 백업
2. 변경 SQL 또는 일회성 마이그레이션 작성
3. 테스트 DB에서 검증
4. 앱 중지
5. 실제 DB 적용
6. 앱 재시작과 `/health` 확인

## 7. 스케줄러

`.env`:

```env
WIKI_SCHEDULER_ENABLED=true
WIKI_CHECK_INTERVAL_HOURS=24
```

현재 스케줄러 실패 이력은 저장되지 않으므로 개발 단계에서는 로그를 별도로 확인해야 한다.

정해진 시각의 수집은 앱 안의 스케줄러가 아니라 Windows 작업 스케줄러가 맡는다(ADR-0017). 이유는 [예정 시각에 수집이 돌지 않았다](retrospectives/scheduler-missed-under-modern-standby.md).

## 8. Docker

```bash
cp .env.example .env
docker compose up -d --build
docker compose logs -f api
```

Ollama는 호스트에서 실행되어야 하며 컨테이너는 `host.docker.internal:11434`에 접근한다.

정적 파일과 앱 코드는 볼륨 mount가 아니라 **이미지에 구워진다**. `app/`이나 `scripts/`를 고쳤다면 `docker compose up -d --build`로 다시 빌드해야 실행 중인 컨테이너에 반영된다. DB만 `wiki-data` 볼륨에 남는다(ADR-0024).

## 9. 정기 수집 운영

### 등록된 작업

Windows 작업 스케줄러가 `scripts/run-collection-task.ps1`을 호출한다.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\run-collection-task.ps1 -Task news
```

`-Task`는 `news`, `youtube`, `mail` 중 하나다. 래퍼는 실행 전에 Docker 엔진과 OAuth 프록시를 확인하고, 응답이 없으면 Docker Desktop을 띄우거나 WSL까지 내렸다 올린다. 로그는 `%LOCALAPPDATA%\artist-ops-agent\task-<작업>.log`에 쌓인다.

메일은 별도 시각이 아니라 뉴스 수집이 끝난 직후에 나간다(ADR-0018). `mail` 작업은 수집이 끝난 뒤 발송만 빠졌을 때 손으로 쓰는 경로다.

`.ps1` 파일에는 한국어가 들어 있어 **UTF-8 BOM으로 저장해야 한다.** BOM이 없으면 PowerShell 5.1이 파싱에 실패한다.

래퍼를 고쳤으면 Docker 없이 돌아가는 확인을 먼저 지난다.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\check-wrapper-timeout.ps1
```

문법 오류와 시간 끊기(`WaitForExit`)를 본다. `통과:`가 나와야 한다.

### 수집 상태 확인

```bash
docker exec artist-operations-agent-api-1 python -c "
from app.database import SessionLocal
from app.models import NewsRun
from sqlalchemy import select
db = SessionLocal()
for r in db.scalars(select(NewsRun).order_by(NewsRun.id.desc()).limit(5)):
    print(r.id, r.status, r.window_start, r.window_end, r.summarized_count)
"
```

### 빠진 날짜 채우기

`run_collection.py`는 항상 직전 날짜만 모은다. 하루를 통째로 건너뛰었다면 `run_news_collection(..., run_at=...)`에 그 다음 날 시각을 넘겨 일회용으로 돌린다. `previous_day_window(run_at)`가 전날을 계산하므로 09-05를 채우려면 `run_at`을 09-06으로 준다.

### 본문·요약이 빈 기사 채우기

날짜는 모였는데 그 안의 기사 몇 건만 본문이 비어 있는 경우다. 수집 때 언론사가
연결을 끊으면 그 기사만 빈 채로 남는다. `news_service` 가 같은 날짜 창을 다시 모을
때 채우기는 하지만, 정기 수집은 어제치만 모으므로 지난 날짜는 다시 오지 않는다.

수집 창을 통째로 다시 돌리지 말고 이 스크립트를 쓴다. 네이버 API 를 다시 부르지
않고, 실행 기록을 덮어쓰지 않고, 메일도 건드리지 않는다. 저장된 링크만 다시 받아
본문·요약을 채우고 그 기사의 벡터를 다시 만든다.

```powershell
docker compose exec -T api python -m scripts.backfill_article_bodies
```

끊김이 겹치면 한 번에 다 못 채운다. `여전히 없음`이 0 이 될 때까지 다시 돌린다.
12-18 에 18건을 두 번 돌려 채웠다.

세어보는 법:

```powershell
docker compose exec -T api python -c "import sqlite3; c=sqlite3.connect('/app/data/app.db'); print(c.execute(\"select count(*) from news_articles where body is null or trim(body)=''\").fetchone()[0])"
```

## 10. 정기 수집 장애 대응

### 메일이 오지 않았다

1. `task-news.log` 마지막 줄에서 종료 코드를 본다
2. 실행 기록이 `completed`인데 `news_mail_logs`에 행이 없으면 발송만 빠진 것이다. `-Task mail`로 보낸다
3. 이미 보낸 실행은 `NewsMailLog`가 막는다. "이미 발송한 수집 결과입니다"는 정상 동작이다
4. 로그에 `메일 생략: 수집된 기사가 없습니다`가 있으면 그날 기사가 0건이다. 기사가 없는 날은 메일을 보내지 않는다
5. `컨테이너 명령이 응답하지 않습니다` 또는 `수집이 ... 안에 끝나지 않아 끊었습니다`가 있으면 Docker가 반쯤 죽은 것이다. 엔진 확인(`docker ps`)은 통과하면서 `docker exec`만 멈추는 상태다. 래퍼가 WSL까지 내렸다 올려 보고, 그래도 안 되면 손으로 복구한다(8절)
6. `시작`은 있는데 `종료`가 없으면 아직 돌고 있거나 침묵한 채 멈춘 것이다. 래퍼는 1시간(`-RunTimeoutSeconds`) 뒤 스스로 끊는다

빠진 날짜는 정기 작업을 그냥 다시 돌리면 메워진다. 같은 구간의 실행 기록은 새 행이 생기지 않고 **그 행이 덮어쓰인다**(`started_at`도 바뀐다). 실패한 실행이 왜 실패했는지 보려면 덮어쓰기 전에 봐야 한다.

### Claude 앱 안에서 로그가 비어 보인다

Claude 데스크톱 앱에서 실행한 명령은 `%LOCALAPPDATA%` 접근이 앱 전용 폴더로 우회된다. 스케줄러가 남긴 실제 로그를 보려면 앱 밖의 터미널을 쓰거나, Docker로 원래 폴더를 읽는다.

```powershell
docker run --rm --entrypoint tail -v "$env:USERPROFILE\AppData\Local\artist-ops-agent:/logs:ro" artist-operations-agent-api -n 50 /logs/task-news.log
```

### 요약이 전부 500으로 실패한다

프록시 `/v1/models` 목록에 있는 모델도 실제로는 접근 권한이 없을 수 있다. 프록시는 이 거절을 500으로 감싸서 내려주므로 재시도(ADR-0026)로 풀리지 않는다. 모델별로 직접 호출해 보고, 되는 모델로 `.env`의 `OPENAI_COMPATIBLE_MODEL`을 바꾼 뒤 `docker compose up -d`로 컨테이너를 다시 만든다.

2026-09-09에 `gpt-5.4-mini`가 목록에서 사라져 `gpt-5.6-luna`로 바꿨다.

### 화면이 계속 "수집 중"

죽은 실행이 상태만 남긴 경우다. 세 시간이 지나면 다음 수집 시도가 실패로 넘기지만(ADR-0027), 그 전에 풀어야 하면 손으로 바꾼다.

```bash
docker exec artist-operations-agent-api-1 python -c "
from app.database import SessionLocal
from app.models import NewsRun
db = SessionLocal()
run = db.get(NewsRun, <run_id>)
run.status = 'failed'
db.commit()
"
```

그다음 수집을 다시 돌리면 빠진 부분만 채운다(ADR-0019). 컨테이너를 재시작해도 풀린다. 경위는 [끝나지 않는 "수집 중"](retrospectives/stuck-running-run-blocks-collection.md).

### Docker 엔진이 응답하지 않음

저전력 대기를 반복하면 엔진이 떠 있는 채로 응답만 못 하는 상태가 된다. 재실행으로는 풀리지 않는다.

**Docker Desktop만 끄고 다시 켜도 풀리지 않는다.** 그렇게 하면 WSL 가상머신이 내려가지 않고 남아 그 상태가 유지된다. 반드시 Docker를 종료한 뒤 `wsl --shutdown`까지 하고 다시 켠다(2026-10-24에 이 순서로 복구했다).

```powershell
Get-Process "Docker Desktop", "com.docker.backend", "com.docker.build" | Stop-Process -Force
wsl --shutdown
Start-Process "$env:LOCALAPPDATA\Programs\DockerDesktop\Docker Desktop.exe"
```

설치 방식에 따라 경로가 `C:\Program Files\Docker\Docker\`일 수도 있다. 래퍼는 `docker` CLI 위치에서 거꾸로 찾는다.

래퍼가 같은 순서를 자동으로 수행하지만, 손으로 확인할 때 쓴다.

### OAuth 프록시가 응답하지 않음

```powershell
Invoke-WebRequest http://127.0.0.1:10531/v1/models
cmd /c "npx openai-oauth --detach"
```

`npx`는 `.cmd`라 `Start-Process`로 직접 부를 수 없다. `--detach`가 콘솔을 놓지 않는 경우가 있어 `-Wait`도 쓰지 않는다. 준비 여부는 위 endpoint로 확인한다.
