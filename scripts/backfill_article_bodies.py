"""본문·요약이 빈 기사를 링크에서 다시 받아 채운다.

같은 날짜 창을 다시 모으면 `news_service` 가 빈 본문을 다시 받지만, 정기 수집은
어제치만 모으므로 지난 날짜는 다시 오지 않는다. 수집 당시 전송이 끊긴 기사가
그렇게 굳는다(2026-12-18 기준 18건, 13개 수집 창에 흩어져 있었다).

네이버 API 를 다시 부르지 않고 이미 저장된 링크만 받는다. 수집 창을 통째로
다시 돌리면 실행 기록이 덮어쓰이고 그룹화·메일까지 걸리는데, 채워야 하는 것은
본문·요약·벡터뿐이다.

    docker compose exec -T api python -m scripts.backfill_article_bodies
"""

from __future__ import annotations

import logging
from functools import partial

from sqlalchemy import delete, or_, select

from app.config import get_settings
from app.database import SessionLocal
from app.models import NewsArticle, NewsChunk
from app.services.news_rag_service import index_news_articles
from app.services.news_pipeline import embed_news_texts
from app.services.news_sources import fetch_article_body, summarize_news_article

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("backfill")


def main() -> None:
    settings = get_settings()
    provider, base_url, model = settings.generation_endpoint(settings.news_ollama_model)
    fetcher = partial(fetch_article_body, keyword=settings.news_keyword)
    summarizer = partial(
        summarize_news_article,
        keyword=settings.news_keyword,
        base_url=base_url,
        model=model,
        provider=provider,
    )

    db = SessionLocal()
    try:
        articles = list(
            db.scalars(
                select(NewsArticle)
                .where(
                    or_(
                        NewsArticle.body.is_(None),
                        NewsArticle.body == "",
                        NewsArticle.content.is_(None),
                        NewsArticle.content == "",
                    )
                )
                .order_by(NewsArticle.pub_date)
            )
        )
        logger.info("본문 또는 요약이 빈 기사 %d건", len(articles))

        filled_body = filled_summary = still_empty = 0
        touched: list[int] = []
        for article in articles:
            if not (article.body or "").strip():
                # 수집 때와 같은 링크를 쓴다. original_link 가 없는 기사도 있다.
                article.body = fetcher(article.original_link or article.link)
                if (article.body or "").strip():
                    filled_body += 1
                    db.commit()
                else:
                    still_empty += 1
                    logger.warning("본문 여전히 없음 id=%s %s", article.id, article.link)
                    continue

            if not (article.summary or "").strip():
                article.summary = summarizer(
                    f"기사 제목: {article.title}\n"
                    f"기사 설명: {article.description}\n\n"
                    f"기사 본문:\n{article.body}"
                )
                filled_summary += 1
                db.commit()
            touched.append(article.id)
            logger.info("채움 id=%s %s", article.id, article.title[:40])

        logger.info(
            "본문 %d건 / 요약 %d건 채움, 여전히 없음 %d건", filled_body, filled_summary, still_empty
        )

        # 본문이 바뀌면 조각 내용도 바뀐다. 기존 조각은 제목·설명만으로 만들어진
        # 것이라 그대로 두면 안 된다. 지우고 나면 "벡터 없는 기사"가 되어
        # index_news_articles 가 집는다(ADR-0037).
        if touched:
            db.execute(delete(NewsChunk).where(NewsChunk.article_id.in_(touched)))
            db.commit()
        counts = index_news_articles(
            db,
            embedder=lambda texts: embed_news_texts(
                texts, settings.ollama_base_url, settings.news_embedding_model
            ),
            model=settings.news_embedding_model,
        )
        logger.info("색인 %s", counts)
    finally:
        db.close()


if __name__ == "__main__":
    main()
