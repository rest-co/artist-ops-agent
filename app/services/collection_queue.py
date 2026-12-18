from __future__ import annotations

import logging
import threading
import uuid
from collections import deque
from datetime import timedelta
from queue import Empty, Queue
from typing import Any, Callable

from fastapi import HTTPException

from sqlalchemy import select

from app.config import get_settings
from app.database import SessionLocal
from app.models import NewsRun, WikiDocument, YouTubeCollectionRun
from app.services.news_pipeline import execute_news_run, index_news_rag_after_collection
from app.services.youtube_pipeline import execute_active_sync, execute_historical_sync
from app.services.wiki_service import check_document
from app.services.news_service import previous_day_window
from app.timezone import now_kst

logger = logging.getLogger(__name__)

_Task = Callable[[], dict[str, Any]]
_jobs: dict[str, dict[str, Any]] = {}
_order: deque[str] = deque()
_queue: Queue[str] = Queue()
_state_lock = threading.Lock()

# 이보다 오래 `running`인 실행은 죽은 것으로 본다. 화면(news.js)이 "중단됨"으로
# 표시하기 시작하는 기준과 같은 값이다.
STALE_RUN_MINUTES = 180


def reset_for_tests() -> None:
    with _state_lock:
        _jobs.clear()
        _order.clear()
    while True:
        try:
            _queue.get_nowait()
            _queue.task_done()
        except Empty:
            return


def recover_interrupted_runs(older_than_minutes: int = 0) -> int:
    """`running`으로 남은 실행을 실패로 넘긴다.

    프로세스나 스레드가 예외로 죽으면 상태를 되돌리는 코드가 실행되지 않아
    `running`이 DB에 그대로 남는다. 그 값이 다음 수집을 막는다. 상태 문자열은
    프로세스가 살아 있다는 증거가 아니다.

    `older_than_minutes=0`이면 전부 넘긴다. 앱이 막 시작한 시점에는 살아 있는
    실행이 없기 때문이다. 수집을 시도할 때는 값을 줘서, 지금 정상적으로 돌고
    있는 실행까지 죽이지 않는다.
    """
    now = now_kst()
    cutoff = now - timedelta(minutes=older_than_minutes)
    with SessionLocal() as db:
        runs = db.scalars(
            select(YouTubeCollectionRun).where(
                YouTubeCollectionRun.status == "running",
                YouTubeCollectionRun.started_at < cutoff,
            )
        ).all()
        news_runs = db.scalars(
            select(NewsRun).where(
                NewsRun.status == "running",
                NewsRun.started_at < cutoff,
            )
        ).all()
        for run in [*runs, *news_runs]:
            run.status = "failed"
            run.error_message = "끝나지 않은 실행 (프로세스가 죽은 것으로 판단)"
            run.completed_at = now
        db.commit()
        return len(runs) + len(news_runs)


def _now() -> str:
    return now_kst().isoformat()


def _worker() -> None:
    while True:
        try:
            job_id = _queue.get()
        except Exception:
            continue
        with _state_lock:
            job = _jobs.get(job_id)
            if job is None:
                _queue.task_done()
                continue
            job["status"] = "running"
            job["started_at"] = _now()
        try:
            result = job["task"]()
            with _state_lock:
                job["status"] = "completed"
                job["result"] = result
                job["completed_at"] = _now()
        except Exception as exc:
            logger.exception("수집 작업 실패: %s", job_id)
            with _state_lock:
                job["status"] = "failed"
                job["error"] = str(exc)
                job["completed_at"] = _now()
        finally:
            _queue.task_done()


threading.Thread(target=_worker, name="collection-queue", daemon=True).start()


def enqueue(kind: str, label: str, task: _Task) -> dict[str, Any]:
    with _state_lock:
        active = next(
            (job for job in _jobs.values() if job["status"] in {"queued", "running"}),
            None,
        )
        if active:
            raise HTTPException(
                status_code=409,
                detail="다른 작업이 수행 중입니다. 완료 후 다시 눌러주세요.",
            )
        job_id = uuid.uuid4().hex
        job = {
            "id": job_id,
            "kind": kind,
            "label": label,
            "status": "queued",
            "created_at": _now(),
            "task": task,
        }
        _jobs[job_id] = job
        _order.append(job_id)
    _queue.put(job_id)
    return {"job_id": job_id, "kind": kind, "label": label, "status": "queued", "position": 1}


def list_jobs() -> list[dict[str, Any]]:
    with _state_lock:
        jobs = []
        for job_id in list(_order)[-30:]:
            job = _jobs.get(job_id)
            if job:
                jobs.append({key: value for key, value in job.items() if key != "task"})
        running = next((job for job in jobs if job["status"] == "running"), None)
        queued = [job for job in jobs if job["status"] == "queued"]
        for index, job in enumerate(queued, start=1):
            job["position"] = index + (1 if running else 0)
        return jobs


def _news_task() -> dict[str, Any]:
    settings = get_settings()
    if not settings.naver_api_client_id or not settings.naver_api_client_secret:
        raise RuntimeError("네이버 뉴스 API 자격 증명이 설정되지 않았습니다.")
    # 죽은 실행이 문지기로 남아 있으면 아래 검사가 영영 통과하지 못한다.
    recover_interrupted_runs(older_than_minutes=STALE_RUN_MINUTES)
    with SessionLocal() as db:
        start_at, end_at = previous_day_window()
        current = db.scalar(
            select(NewsRun).where(
                NewsRun.keyword == settings.news_keyword,
                NewsRun.window_start == start_at,
                NewsRun.window_end == end_at,
            )
        )
        if current and current.status == "running":
            raise RuntimeError("뉴스 수집 중입니다.")
        if current and current.status == "completed":
            raise RuntimeError("최신 뉴스가 이미 수집되어 있습니다.")
        if current and current.status == "failed":
            db.delete(current)
            db.commit()
        try:
            run = execute_news_run(db, settings)
            index_news_rag_after_collection(db, settings, run_id=run.id)
            return {
                "run_id": run.id,
                "status": run.status,
                "found_count": run.found_count,
                "saved_count": run.saved_count,
                "summarized_count": run.summarized_count,
            }
        except Exception:
            db.rollback()
            raise


def _youtube_task(scope: str, video_format: str) -> dict[str, Any]:
    settings = get_settings()
    if not settings.youtube_api_key or not settings.youtube_channel_url:
        raise RuntimeError("YOUTUBE_API_KEY와 YOUTUBE_CHANNEL_URL 설정이 필요합니다.")
    with SessionLocal() as db:
        if scope == "active":
            run = execute_active_sync(db, settings, video_format)
        else:
            run = execute_historical_sync(db, settings, video_format)
        return {
            "run_id": run.id,
            "status": run.status,
            "found_count": run.found_count,
            "saved_count": run.saved_count,
            "analyzed_count": run.analyzed_count,
        }


def youtube_all_task(scope: str) -> dict[str, Any]:
    settings = get_settings()
    if not settings.youtube_api_key or not settings.youtube_channel_url:
        raise RuntimeError("YOUTUBE_API_KEY와 YOUTUBE_CHANNEL_URL 설정이 필요합니다.")
    results = []
    with SessionLocal() as db:
        for video_format in ("video", "shorts"):
            run = (
                execute_active_sync(db, settings, video_format)
                if scope == "active"
                else execute_historical_sync(db, settings, video_format)
            )
            results.append({"run_id": run.id, "status": run.status})
    return {"status": "completed", "runs": results}


def _wiki_task(document_id: int) -> dict[str, Any]:
    with SessionLocal() as db:
        document = db.get(WikiDocument, document_id)
        if document is None:
            raise RuntimeError("등록된 문서를 찾을 수 없습니다.")
        return check_document(db, document, get_settings())


def task_for(kind: str, video_format: str | None = None, document_id: int | None = None) -> tuple[str, _Task]:
    if kind == "news":
        return "뉴스 수집", _news_task
    if kind in {"active", "historical"} and video_format in {"video", "shorts"}:
        label = f"{'최신' if kind == 'active' else '과거'} {'Shorts' if video_format == 'shorts' else '일반 동영상'}"
        return f"YouTube {label}", lambda: _youtube_task(kind, video_format)
    if kind == "wiki" and document_id is not None:
        return "나무위키 문서 확인", lambda: _wiki_task(document_id)
    raise ValueError("지원하지 않는 수집 작업입니다.")
