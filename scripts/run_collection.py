"""Windows 작업 스케줄러가 호출하는 수집 실행기.

앱 안의 스케줄러는 저전력 대기 중 시간이 흐르지 않아 예정 시각을 놓친다.
그래서 시각을 지키는 일은 Windows에 맡기고, 이 스크립트는 호출받은 작업만 실행한다.

사용법:
    python scripts/run_collection.py news
    python scripts/run_collection.py youtube
    python scripts/run_collection.py mail
"""

import logging
import sys

from app.config import get_settings
from app.database import SessionLocal
from app.services.news_mailer import send_latest_news_mail, send_news_mail
from app.services.news_pipeline import execute_news_run, index_news_rag_after_collection
from app.services.youtube_pipeline import execute_active_sync, execute_historical_sync

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("run_collection")


def run_news() -> None:
    settings = get_settings()
    with SessionLocal() as db:
        run = execute_news_run(db, settings)
        logger.info(
            "뉴스 수집 %s: 범위 %s ~ %s, 검색 %s건, 저장 %s건, 요약 %s건",
            run.status,
            run.window_start,
            run.window_end,
            run.found_count,
            run.saved_count,
            run.summarized_count,
        )
        if run.status != "completed":
            return

        # 수집 직후에 보낸다. 별도 시각에 두면 그때 Docker가 저전력에서 깨어나지
        # 못해 실패하는 일이 잦았다. 여기는 방금 수집이 끝난 시점이라 확실히 살아 있다.
        # 색인보다 먼저 보낸다. 메일은 DB의 요약으로 만들어 색인과 상관이 없는데,
        # 색인 뒤에 두었더니 색인 timeout이 메일까지 막았다(09-22).
        # 발송 실패가 수집 실패가 되지 않도록 예외는 삼킨다.
        if settings.news_mail_enabled:
            try:
                result = send_news_mail(db, settings, run)
                logger.info(
                    "메일 %s: %s",
                    "발송" if result.get("sent") else "생략",
                    result.get("reason") or f"기사 {result.get('article_count')}건",
                )
            except Exception:
                logger.exception("메일 발송 실패 (수집은 완료됨)")

        # 색인 실패는 삼키지 않는다. 작업이 실패로 남아야 다음에 알아챈다.
        stats = index_news_rag_after_collection(db, settings, run_id=run.id)
        logger.info("뉴스 색인: %s", stats)


def run_youtube() -> None:
    settings = get_settings()
    for video_format in ("video", "shorts"):
        with SessionLocal() as db:
            execute_active_sync(db, settings, video_format=video_format)
            execute_historical_sync(db, settings, video_format=video_format)
            logger.info("YouTube %s 수집 완료", video_format)


def run_mail() -> None:
    settings = get_settings()
    if not settings.news_mail_enabled:
        logger.info("메일 발송이 꺼져 있습니다 (NEWS_MAIL_ENABLED=false)")
        return
    with SessionLocal() as db:
        result = send_latest_news_mail(db, settings)
        if result.get("sent"):
            logger.info(
                "메일 발송 완료: 기사 %s건, 주제 %s개 → %s",
                result["article_count"],
                result["group_count"],
                ", ".join(result["recipients"]),
            )
        else:
            logger.info("메일 발송 안 함: %s", result.get("reason"))


TASKS = {"news": run_news, "youtube": run_youtube, "mail": run_mail}


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in TASKS:
        print(f"사용법: python scripts/run_collection.py [{' | '.join(TASKS)}]")
        return 2
    name = sys.argv[1]
    try:
        TASKS[name]()
    except Exception:
        logger.exception("%s 수집 실패", name)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
