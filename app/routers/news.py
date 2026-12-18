"""뉴스 화면이 부르는 HTTP 엔드포인트.

라우터는 **경계**다. 바깥(브라우저)의 말을 안쪽(서비스)의 말로 바꾸고,
결과를 다시 JSON으로 바꿔 돌려준다. 그래서 라우터에는 세 가지만 있어야 한다.

    1. 입력 확인      값이 있는가, 권한이 있는가
    2. 서비스 호출    실제 일은 app/services/ 가 한다
    3. 응답 모양 만들기

수집 절차나 요약 방법 같은 건 여기 없다. 그게 라우터에 들어오기 시작하면
테스트할 때 HTTP를 통해서만 확인할 수 있게 되어 점점 느려진다.

    브라우저 → 라우터 → 서비스 → 모델(DB)
              (여기)   (실제 일)  (저장)
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import NewsArticle, NewsRun
from app.services.news_service import previous_day_window
from app.services.collection_queue import enqueue, task_for
from app.services.admin_auth import require_admin


# prefix를 주면 아래 모든 경로 앞에 /news 가 붙는다. @router.get("/overview")는
# 실제로 GET /news/overview 가 된다. tags는 /docs 문서에서 묶어 보여주는 이름이다.
router = APIRouter(prefix="/news", tags=["news"])


def _news_control(run: NewsRun | None) -> dict:
    _, current_window_end = previous_day_window()
    current = run is not None and run.window_end == current_window_end
    return {
        "running": bool(current and run.status == "running"),
        "cooldown": bool(current and run.status == "completed"),
        "remaining_seconds": 0,
        "can_collect": not current or run.status not in {"running", "completed"},
    }


def _article_payload(article: NewsArticle) -> dict:
    return {
        "id": article.id,
        "title": article.title,
        "description": article.description,
        "link": article.link,
        "original_link": article.original_link,
        "published_at": article.published_at,
        "summary": article.summary,
    }


def _cluster_payloads(articles: list[NewsArticle]) -> list[dict]:
    by_id = {article.id: article for article in articles}
    groups: dict[int, list[NewsArticle]] = {}
    for article in articles:
        representative_id = article.representative_article_id or article.id
        groups.setdefault(representative_id, []).append(article)
    return [
        {
            "representative": _article_payload(by_id.get(representative_id, members[0])),
            "article_count": len(members),
            "articles": [_article_payload(article) for article in members],
        }
        for representative_id, members in groups.items()
    ]


@router.get("/overview")
def get_news_overview(db: Session = Depends(get_db)):
    """뉴스 화면이 한 번에 그릴 수 있도록 최신 수집 결과를 모아 준다.

    `db: Session = Depends(get_db)` 가 이 함수의 유일한 준비물이다. FastAPI가
    요청을 받을 때 get_db를 실행해 세션을 만들어 넣어주고, 응답 후 닫는다.
    이 함수 안에서는 세션을 열거나 닫는 코드가 필요 없다.

    아직 한 번도 수집하지 않은 경우를 따로 처리한다. 빈 화면과 "수집한 적 없음"은
    사용자에게 다른 뜻이기 때문이다.
    """
    settings = get_settings()
    configured = bool(
        settings.naver_api_client_id and settings.naver_api_client_secret
    )
    run = db.scalar(
        select(NewsRun).order_by(NewsRun.window_end.desc(), NewsRun.id.desc()).limit(1)
    )
    if run is None:
        start_at, end_at = previous_day_window()
        return {
            "status": "never_run",
            "collection_control": _news_control(None),
            "configured": configured,
            "schedule": "매일 00:00 Asia/Seoul",
            "keyword": settings.news_keyword,
            "window_start": start_at,
            "window_end": end_at,
            "found_count": 0,
            "saved_count": 0,
            "summarized_count": 0,
            "classified_count": 0,
            "completed_at": None,
            "error_message": None,
            "articles": [],
            "clusters": [],
        }

    articles = list(
        db.scalars(
            select(NewsArticle)
            .where(NewsArticle.run_id == run.id)
            .order_by(NewsArticle.published_at.desc(), NewsArticle.id.desc())
        )
    )
    articles = [
        article
        for article in articles
        if f"{run.keyword} 관련 내용 없음" not in (article.summary or "")
    ]
    return {
        "run_id": run.id,
        "collection_control": _news_control(run),
        "status": run.status,
        "configured": configured,
        "schedule": "매일 00:00 Asia/Seoul",
        "keyword": run.keyword,
        "window_start": run.window_start,
        "window_end": run.window_end,
        # run의 카운터는 `이번 실행에서 한 일`을 센다. 중단된 실행을 이어서 돌리면
        # 앞서 처리한 건 다시 세지 않아 화면 숫자가 실제보다 작아진다.
        # 화면은 `이 날짜에 몇 건 있나`를 보여주는 자리이므로 저장된 행을 센다.
        "found_count": run.found_count,
        "saved_count": db.scalar(
            select(func.count(NewsArticle.id)).where(NewsArticle.run_id == run.id)
        ),
        "summarized_count": db.scalar(
            select(func.count(NewsArticle.id)).where(
                NewsArticle.run_id == run.id, NewsArticle.summary.is_not(None)
            )
        ),
        "classified_count": len(_cluster_payloads(articles)),
        "started_at": run.started_at,
        "completed_at": run.completed_at,
        "error_message": run.error_message,
        "articles": [_article_payload(article) for article in articles],
        "clusters": _cluster_payloads(articles),
    }


@router.post("/run")
def run_news_now(
    db: Session = Depends(get_db),
    _: bool = Depends(require_admin),
):
    """수집을 시작시킨다. 여기서 수집을 직접 하지는 않는다.

    `Depends(require_admin)` 는 값을 쓰려고 받는 게 아니라 **관문**이다. 인증이
    없으면 require_admin이 예외를 던져 함수 본문에 들어오지도 못한다. 그래서
    변수명이 `_` 다 — 받아쓰지 않는다는 뜻이다.

    실제 수집은 큐에 맡긴다(enqueue). 수집은 몇 분씩 걸리는데 HTTP 응답을 그때까지
    붙잡고 있을 수 없고, 여러 명이 눌러도 한 번에 하나만 돌아야 하기 때문이다.
    """
    settings = get_settings()
    if not settings.naver_api_client_id or not settings.naver_api_client_secret:
        raise HTTPException(503, "네이버 뉴스 API 자격 증명이 설정되지 않았습니다.")
    label, task = task_for("news")
    return enqueue("news", label, task)
