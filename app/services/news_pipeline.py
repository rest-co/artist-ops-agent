import logging
from functools import partial

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import NewsArticle, NewsChunk, NewsRun
from app.services.news_grouping import (
    NewsGroupingError,
    group_news_articles,
    group_news_articles_by_llm,
)
from app.services.ollama import chat
from app.services.news_service import run_news_collection
from app.services.news_sources import (
    fetch_article_body,
    search_naver_news,
    summarize_news_article,
)
from app.services.news_rag_service import embed_news_texts, index_news_articles


def index_news_rag_after_collection(
    db: Session, settings: Settings, *, run_id: int
) -> dict[str, int]:
    """이번 수집 기사를 다시 색인하고, 그동안 빠졌던 기사도 함께 줍는다.

    수집은 끝난 run 의 빠진 본문·요약을 나중에 채우기도 한다. 그래서 이번 run 의
    조각은 지우고 다시 만든다. 지우고 나면 그 기사들이 "벡터 없는 기사"가 되므로,
    같은 호출이 예전에 색인이 끊겨 빠졌던 기사까지 한꺼번에 집는다(ADR-0037).
    """
    db.execute(
        delete(NewsChunk).where(
            NewsChunk.article_id.in_(
                select(NewsArticle.id).where(NewsArticle.run_id == run_id)
            )
        )
    )
    db.commit()
    return index_news_articles(
        db,
        embedder=lambda texts: embed_news_texts(
            texts,
            settings.ollama_base_url,
            settings.news_embedding_model,
        ),
        model=settings.news_embedding_model,
    )


logger = logging.getLogger(__name__)


def build_news_grouper(settings: Settings):
    """LLM으로 기사를 묶되, 실패하면 규칙 기반 그룹화로 대체한다.

    그룹화가 실패했다고 수집 결과 전체를 버리지는 않는다.
    """
    provider, base_url, model = settings.generation_endpoint(settings.news_ollama_model)

    def chat_client(messages: list[dict]) -> dict:
        return chat(base_url, model, messages, json_format=True, provider=provider)

    def grouper(articles):
        try:
            return group_news_articles_by_llm(articles, chat_client=chat_client)
        except (NewsGroupingError, RuntimeError) as exc:
            logger.warning("LLM 뉴스 그룹화 실패, 규칙 기반으로 대체합니다: %s", exc)
            return group_news_articles(articles)

    return grouper


def execute_news_run(db: Session, settings: Settings) -> NewsRun:
    provider, base_url, model = settings.generation_endpoint(settings.news_ollama_model)
    searcher = partial(
        search_naver_news,
        client_id=settings.naver_api_client_id,
        client_secret=settings.naver_api_client_secret,
    )
    summarizer = partial(
        summarize_news_article,
        keyword=settings.news_keyword,
        base_url=base_url,
        model=model,
        provider=provider,
    )
    return run_news_collection(
        db,
        keyword=settings.news_keyword,
        searcher=searcher,
        article_fetcher=partial(fetch_article_body, keyword=settings.news_keyword),
        summarizer=summarizer,
        grouper=build_news_grouper(settings),
    )
