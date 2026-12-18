import logging

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import select

from app.config import get_settings
from app.database import SessionLocal
from app.models import WikiDocument
from app.services.news_pipeline import execute_news_run, index_news_rag_after_collection
from app.services.operations import sync_operational_state
from app.services.youtube_pipeline import execute_active_sync, execute_historical_sync
from app.services.wiki_service import check_document


logger = logging.getLogger(__name__)

# 예정 시각에 PC가 꺼져 있거나 절전이면 APScheduler는 기본적으로 그 실행을 건너뛴다.
# 하루 한 번 도는 수집은 늦게 실행돼도 같은 대상(직전 날짜)을 가져오므로,
# 다시 켠 뒤 반나절 안이면 그날 몫을 채우도록 한다.
DAILY_MISFIRE_GRACE_SECONDS = 12 * 60 * 60


def run_all_wiki_checks() -> None:
    settings = get_settings()
    with SessionLocal() as db:
        documents = db.scalars(
            select(WikiDocument).where(WikiDocument.enabled.is_(True))
        ).all()
        for document in documents:
            try:
                check_document(db, document, settings)
            except Exception:
                db.rollback()
        sync_operational_state(db)


def run_daily_news_collection() -> None:
    settings = get_settings()
    if not settings.naver_api_client_id or not settings.naver_api_client_secret:
        logger.error("뉴스 수집 생략: 네이버 뉴스 API 자격 증명이 설정되지 않았습니다.")
        return
    with SessionLocal() as db:
        try:
            run = execute_news_run(db, settings)
            index_news_rag_after_collection(db, settings, run_id=run.id)
            sync_operational_state(db)
        except Exception:
            db.rollback()
            logger.exception("일일 뉴스 수집 실패")


def _youtube_is_configured(settings) -> bool:
    return bool(settings.youtube_api_key and settings.youtube_channel_url)


def run_daily_youtube_collection() -> None:
    settings = get_settings()
    if not _youtube_is_configured(settings):
        logger.error("YouTube 수집 생략: API 키와 채널 URL이 필요합니다.")
        return
    for video_format in ("video", "shorts"):
        with SessionLocal() as db:
            try:
                execute_active_sync(db, settings, video_format=video_format)
                execute_historical_sync(db, settings, video_format=video_format)
                sync_operational_state(db)
            except Exception:
                db.rollback()
                logger.exception("YouTube %s 수집 실패", video_format)


def build_scheduler() -> BackgroundScheduler:
    settings = get_settings()
    scheduler = BackgroundScheduler(timezone="Asia/Seoul")
    if settings.wiki_scheduler_enabled:
        scheduler.add_job(
            run_all_wiki_checks,
            "interval",
            hours=settings.wiki_check_interval_hours,
            id="wiki-check",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=settings.wiki_check_interval_hours * 60 * 60,
        )
    if settings.news_scheduler_enabled:
        scheduler.add_job(
            run_daily_news_collection,
            "cron",
            hour=0,
            minute=0,
            second=0,
            id="news-daily",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=DAILY_MISFIRE_GRACE_SECONDS,
        )
    if settings.youtube_scheduler_enabled:
        scheduler.add_job(
            run_daily_youtube_collection,
            "cron",
            hour=2,
            minute=0,
            second=0,
            id="youtube-daily",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=DAILY_MISFIRE_GRACE_SECONDS,
        )
    return scheduler

