from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.schemas import (
    NewsRagIndexOut,
    NewsRagIndexRequest,
    NewsRagSearchOut,
    NewsRagSearchRequest,
)
from app.services.news_rag_service import (
    NewsRagError,
    embed_news_texts,
    index_news_articles,
    rebuild_news_articles,
)
from app.services.news_search_service import answer_news_question
from app.services.ollama import chat


router = APIRouter(prefix="/api/news-rag", tags=["news-rag"])


def _embedder(settings):
    return lambda texts: embed_news_texts(
        texts,
        settings.ollama_base_url,
        settings.news_embedding_model,
    )


def _chat_client(settings):
    provider, base_url, model = settings.generation_endpoint(settings.news_ollama_model)
    return lambda messages: chat(
        base_url,
        model,
        messages,
        json_format=True,
        provider=provider,
    )


@router.post("/index", response_model=NewsRagIndexOut)
def index_news_rag(
    payload: NewsRagIndexRequest,
    db: Session = Depends(get_db),
):
    settings = get_settings()
    try:
        if payload.rebuild:
            return rebuild_news_articles(
                db,
                embedder=_embedder(settings),
                model=settings.news_embedding_model,
            )
        return index_news_articles(
            db,
            embedder=_embedder(settings),
            model=settings.news_embedding_model,
            replace_existing=payload.replace_existing,
        )
    except (NewsRagError, RuntimeError, ValueError) as exc:
        raise HTTPException(502, str(exc)) from exc


@router.post("/search", response_model=NewsRagSearchOut)
def search_news_rag(
    payload: NewsRagSearchRequest,
    db: Session = Depends(get_db),
):
    settings = get_settings()
    try:
        result = answer_news_question(
            db,
            payload.question.strip(),
            query_embedder=lambda question: _embedder(settings)([question])[0],
            chat_client=_chat_client(settings),
            embedding_model=settings.news_embedding_model,
            top_k=payload.top_k,
            include_group_articles=payload.include_group_articles,
        )
        return {"question": payload.question.strip(), **result}
    except (NewsRagError, RuntimeError, ValueError) as exc:
        raise HTTPException(502, str(exc)) from exc
