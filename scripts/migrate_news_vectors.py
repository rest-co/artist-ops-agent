"""chroma 에 있던 뉴스 벡터를 app.db 의 news_chunks 로 옮긴다(ADR-0037).

한 번만 쓰는 스크립트다. 벡터는 app.db 의 기사에서 다시 만들 수 있으므로,
잘못되면 chroma 를 지우지 말고 이 스크립트를 다시 돌리면 된다.

    docker compose exec -T api python -m scripts.migrate_news_vectors

chroma 의 `embeddings_queue` 는 잘려 있어 sqlite 파일을 직접 읽으면 일부만
나온다. 반드시 chromadb API 로 꺼내야 한다.
"""

import logging
import os
import sys

from sqlalchemy import func, select

from app.config import get_settings
from app.database import SessionLocal
from app.models import NewsArticle, NewsChunk
from app.services.news_rag_service import pack_embedding

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("migrate_news_vectors")

# 설정에서 뺀 값이라 여기 둔다. 옮기고 나면 앱은 이 경로를 쓰지 않는다.
CHROMA_PATH = os.environ.get("NEWS_CHROMA_PATH", "./data/chroma_news")
CHROMA_COLLECTION = os.environ.get("NEWS_CHROMA_COLLECTION", "news_articles")


def main() -> int:
    settings = get_settings()
    try:
        import chromadb
    except ImportError:
        logger.error("chromadb 가 설치돼 있지 않습니다. requirements 를 되돌린 이미지로 돌리세요.")
        return 1

    client = chromadb.PersistentClient(path=CHROMA_PATH)
    collection = client.get_collection(CHROMA_COLLECTION)
    payload = collection.get(include=["embeddings", "metadatas"])
    logger.info("chroma 조각 %d개", len(payload["ids"]))

    db = SessionLocal()
    try:
        known_ids = set(db.scalars(select(NewsArticle.id)))
        existing = db.scalar(select(func.count()).select_from(NewsChunk)) or 0
        if existing:
            logger.error("news_chunks 에 이미 %d개가 있습니다. 먼저 비우고 돌리세요.", existing)
            return 1

        moved = 0
        skipped_ghost = 0
        seen: set[tuple[int, int]] = set()
        for metadata, embedding in zip(payload["metadatas"], payload["embeddings"]):
            article_id = int(metadata["article_id"])
            chunk_index = int(metadata["chunk_index"])
            if article_id not in known_ids:
                skipped_ghost += 1
                continue
            if (article_id, chunk_index) in seen:
                continue
            seen.add((article_id, chunk_index))
            db.add(
                NewsChunk(
                    article_id=article_id,
                    chunk_index=chunk_index,
                    embedding=pack_embedding(embedding),
                    embedding_model=settings.news_embedding_model,
                )
            )
            moved += 1
            if moved % 1000 == 0:
                db.commit()
                logger.info("  %d개 옮김", moved)
        db.commit()

        indexed_articles = db.scalar(
            select(func.count(func.distinct(NewsChunk.article_id)))
        ) or 0
        total_articles = len(known_ids)
        logger.info("")
        logger.info("옮긴 조각        %d개", moved)
        logger.info("유령(기사 없음)  %d개", skipped_ghost)
        logger.info("벡터 있는 기사   %d / %d", indexed_articles, total_articles)
        logger.info("벡터 없는 기사   %d개 — 다음 수집이나 /api/news-rag/index 가 채운다",
                    total_articles - indexed_articles)
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
