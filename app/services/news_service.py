"""뉴스 수집의 본체. 무엇을 언제 모으고 어떤 순서로 처리할지를 정한다.

## 이 파일에서 눈여겨볼 것 두 가지

**1. 바깥일을 직접 하지 않는다**

`run_news_collection`은 네이버 API도 부르지 않고 LLM도 부르지 않는다. 대신
그 일을 하는 함수를 인자로 받는다.

    run_news_collection(db, keyword=..., searcher=..., article_fetcher=...,
                        summarizer=..., grouper=...)

이렇게 해두면 테스트에서 진짜 API 대신 가짜 함수를 넣을 수 있다. 이 프로젝트의
테스트 130여 개가 5초 안에 도는 이유가 여기 있다. 실제 연결은 news_pipeline.py가
맡는다 — "무엇을 할지"와 "무엇으로 할지"를 나눈 것이다.

**2. 부분적으로 성공한 상태를 다룬다**

수집은 중간에 끊긴다. 프록시가 꺼져 있거나, PC가 절전에 들어가거나. 그래서
"성공/실패" 두 가지가 아니라 **어디까지 됐는지**를 기준으로 움직인다.

    기사가 이미 저장돼 있는가        → 저장은 건너뛴다
    본문이 비어 있는가              → 다시 가져온다
    요약이 비어 있는가              → 채운다

이게 없으면 한 번 실패한 날짜는 영영 복구할 수 없다. 실제로 그런 적이 있었다.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import NewsArticle, NewsRun, utcnow
from app.services.news_grouping import assign_representative_articles, group_news_articles


KST = ZoneInfo("Asia/Seoul")


@dataclass(frozen=True)
class NewsCandidate:
    title: str
    description: str
    link: str
    original_link: str | None
    published_at: datetime


NewsSearcher = Callable[[str, datetime, datetime], list[NewsCandidate]]
ArticleFetcher = Callable[[str], str | None]
NewsSummarizer = Callable[[str], str]


def previous_day_window(run_at: datetime | None = None) -> tuple[datetime, datetime]:
    """실행 시각을 기준으로 직전 KST 달력일의 반개구간을 반환한다.

    반개구간이란 시작은 포함하고 끝은 제외한다는 뜻이다.

        8월 17일 새벽 3시에 실행하면
        → 8월 16일 00:00 (포함) ~ 8월 17일 00:00 (제외)

    끝을 제외하는 이유는 경계에 걸친 기사가 이틀에 중복으로 들어가지 않게 하기
    위해서다. 17일 00:00:00에 나온 기사는 17일 몫이다.

    그리고 이 계산이 실행 시각에만 의존하기 때문에, 00시에 돌든 오전 9시에 돌든
    같은 날짜를 모은다. 스케줄을 놓쳐 늦게 실행돼도 결과가 달라지지 않는다.
    """
    current = run_at or datetime.now(KST)
    if current.tzinfo is None:
        current = current.replace(tzinfo=KST)
    else:
        current = current.astimezone(KST)
    end_at = current.replace(hour=0, minute=0, second=0, microsecond=0)
    return end_at - timedelta(days=1), end_at


def run_news_collection(
    db: Session,
    *,
    keyword: str,
    searcher: NewsSearcher,
    article_fetcher: ArticleFetcher,
    summarizer: NewsSummarizer,
    grouper: Callable[[list[NewsArticle]], list[list[NewsArticle]]] | None = None,
    run_at: datetime | None = None,
) -> NewsRun:
    """완료된 직전 KST 날짜 범위의 뉴스를 수집하고 처리 결과를 저장한다."""
    start_at, end_at = previous_day_window(run_at)
    run = db.scalar(
        select(NewsRun).where(
            NewsRun.keyword == keyword,
            NewsRun.window_start == start_at,
            NewsRun.window_end == end_at,
        )
    )
    if run is not None and run.status == "completed":
        incomplete = db.scalar(
            select(func.count(NewsArticle.id)).where(
                NewsArticle.run_id == run.id,
                or_(
                    NewsArticle.body.is_(None),
                    func.trim(NewsArticle.body) == "",
                    NewsArticle.summary.is_(None),
                    func.trim(NewsArticle.summary) == "",
                ),
            )
        )
        if not incomplete:
            # 같은 날짜를 두 번 모으지 않는다.
            return run
        # 완료로 표시됐어도 본문이나 요약이 빈 기사가 남아 있으면 다시 채운다.
    if run is None:
        run = NewsRun(
            keyword=keyword,
            window_start=start_at,
            window_end=end_at,
            status="running",
        )
        db.add(run)
    else:
        # 실패하거나 중단된 기록은 다시 쓴다. 한 번 실패했다고 그날을 영영
        # 못 모으면 안 되기 때문이다. 이미 저장된 기사는 중복 확인에서 걸러진다.
        run.status = "running"
        run.found_count = 0
        run.saved_count = 0
        run.summarized_count = 0
        run.error_message = None
        run.started_at = utcnow()
        run.completed_at = None
    db.commit()
    db.refresh(run)

    try:
        candidates = searcher(keyword, start_at, end_at)
        run.found_count = len(candidates)
        db.commit()
        for candidate in candidates:
            article = db.scalar(
                select(NewsArticle).where(NewsArticle.link == candidate.link)
            )
            if article is not None and article.run_id != run.id:
                # 다른 날짜 실행에서 이미 저장한 기사는 건드리지 않는다.
                continue

            if article is None:
                article = NewsArticle(
                    run_id=run.id,
                    title=candidate.title,
                    description=candidate.description,
                    link=candidate.link,
                    original_link=candidate.original_link,
                    published_at=candidate.published_at,
                    body=article_fetcher(candidate.link),
                )
                db.add(article)
                run.saved_count += 1
                db.commit()
            elif not (article.body or "").strip():
                # 지난 시도에서 본문을 못 가져왔다면 다시 시도한다.
                article.body = article_fetcher(candidate.link)
                db.commit()

            # 저장은 됐는데 요약이 비어 있는 기사를 채운다. 중간에 실패한 실행이
            # 남긴 기사가 요약 없이 굳어버리지 않도록 한다.
            if (article.body or "").strip() and not (article.summary or "").strip():
                summary_input = (
                    f"기사 제목: {article.title}\n"
                    f"기사 설명: {article.description}\n\n"
                    f"기사 본문:\n{article.body}"
                )
                article.summary = summarizer(summary_input)
                run.summarized_count += 1
                db.commit()
        run_articles = list(
            db.scalars(
                select(NewsArticle)
                .where(NewsArticle.run_id == run.id)
                .order_by(NewsArticle.id)
            )
        )
        assign_representative_articles(run_articles, grouper=grouper or group_news_articles)
        db.commit()
        run.status = "completed"
        run.completed_at = utcnow()
        db.commit()
        db.refresh(run)
        return run
    except Exception as exc:
        db.rollback()
        failed_run = db.get(NewsRun, run.id)
        if failed_run is not None:
            failed_run.status = "failed"
            failed_run.error_message = str(exc)
            failed_run.completed_at = utcnow()
            db.commit()
        raise
