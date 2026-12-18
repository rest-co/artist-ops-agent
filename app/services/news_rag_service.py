from collections.abc import Callable
from datetime import datetime

import numpy as np
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import NewsArticle, NewsChunk
from app.services.wiki_rag import WikiRagError, embed_texts


Embedder = Callable[[list[str]], list[list[float]]]


class NewsRagError(RuntimeError):
    pass


# 이 PC의 Ollama는 1200자 조각 하나에 10초쯤 걸린다. 기사 조각을 한 번에 보내면
# 긴 기사(09-22, 17,600자·18조각)가 timeout 120초를 넘겨 색인 전체가 멈췄다.
# 4개씩이면 요청 하나가 40초 안팎이다.
NEWS_EMBED_BATCH_SIZE = 4


def embed_news_texts(
    texts: list[str], base_url: str, model: str, timeout: int = 120
) -> list[list[float]]:
    """위키와 같은 Ollama 임베딩을 조각 단위로 나눠 부른다."""
    try:
        return embed_texts(texts, base_url, model, timeout=timeout, batch_size=NEWS_EMBED_BATCH_SIZE)
    except WikiRagError as exc:
        raise NewsRagError(f"뉴스 {exc}") from exc


def pack_embedding(values) -> bytes:
    """임베딩을 float32 BLOB 으로 만든다.

    위키처럼 JSON 문자열로 두면 검색할 때마다 전부 `json.loads` 해야 한다.
    6,175개 기준 978ms 였다. BLOB 은 `np.frombuffer` 한 번이라 1ms 다(ADR-0037).
    """
    return np.asarray(values, dtype=np.float32).tobytes()


def article_to_document(article: NewsArticle) -> Document:
    """뉴스 DB 한 행을 의미 검색용 본문과 추적용 metadata로 분리한다."""
    page_content = (
        f"제목: {article.title}\n"
        f"요약: {article.summary or article.description or ''}\n"
        f"본문: {article.body or ''}"
    ).strip()
    representative_article_id = article.representative_article_id
    return Document(
        page_content=page_content,
        metadata={
            "article_id": article.id,
            "title": article.title,
            "published_at": article.published_at.isoformat(),
            "link": article.link,
            "original_link": article.original_link,
            "representative_article_id": representative_article_id,
            "news_group_id": representative_article_id or article.id,
        },
    )


def build_article_chunks(
    article: NewsArticle, *, chunk_size: int = 1200, chunk_overlap: int = 150
) -> list[Document]:
    """긴 기사만 문단 우선 규칙으로 나누고 모든 chunk에 원본 metadata를 유지한다."""
    document = article_to_document(article)
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    chunks = splitter.split_documents([document])
    for index, chunk in enumerate(chunks):
        chunk.metadata = {**document.metadata, "chunk_index": index}
    return chunks


def unindexed_articles(db: Session, model: str) -> list[NewsArticle]:
    """벡터가 없거나 다른 모델로 만든 기사를 id 순으로 돌려준다."""
    indexed = select(NewsChunk.article_id).where(NewsChunk.embedding_model == model)
    return list(
        db.scalars(
            select(NewsArticle).where(NewsArticle.id.not_in(indexed)).order_by(NewsArticle.id)
        )
    )


def index_news_articles(
    db: Session,
    *,
    embedder: Embedder,
    model: str,
    replace_existing: bool = False,
) -> dict[str, int]:
    """벡터가 없는 기사만 골라 색인한다.

    수집 단위(run_id)가 아니라 "벡터 없는 기사" 기준으로 고르는 것이 핵심이다.
    run 단위로 돌리면 그 run 에서 색인이 끊겼을 때 다음 수집이 자기 run 만 보고
    지나간다. 실제로 118번 중 3번이 끊겨 48건이 검색에서 사라져 있었고, 두 DB 를
    따로 세어보기 전에는 알 방법도 없었다(ADR-0037).

    기사 하나를 마칠 때마다 commit 한다. 중간에 끊겨도 거기까지는 남고, 남은
    것은 다음 호출이 "벡터 없는 기사"로 다시 집는다.

    `replace_existing` 은 이미 색인된 기사도 다시 만든다. 기사 단위로 지우고 바로
    새로 넣으므로, 도중에 끊겨도 아직 손대지 않은 기사의 벡터는 그대로 있다.
    """
    counts = {"indexed_articles": 0, "indexed_chunks": 0, "skipped_articles": 0}
    if replace_existing:
        targets = list(db.scalars(select(NewsArticle).order_by(NewsArticle.id)))
    else:
        targets = unindexed_articles(db, model)
        counts["skipped_articles"] = (
            db.scalar(
                select(func.count(func.distinct(NewsChunk.article_id))).where(
                    NewsChunk.embedding_model == model
                )
            )
            or 0
        )

    for article in targets:
        chunks = build_article_chunks(article)
        if not chunks:
            continue
        embeddings = embedder([chunk.page_content for chunk in chunks])
        if len(embeddings) != len(chunks):
            raise NewsRagError("뉴스 chunk 수와 임베딩 수가 일치하지 않습니다.")
        db.execute(delete(NewsChunk).where(NewsChunk.article_id == article.id))
        db.add_all(
            [
                NewsChunk(
                    article_id=article.id,
                    chunk_index=chunk.metadata["chunk_index"],
                    embedding=pack_embedding(embedding),
                    embedding_model=model,
                )
                for chunk, embedding in zip(chunks, embeddings)
            ]
        )
        db.commit()
        counts["indexed_articles"] += 1
        counts["indexed_chunks"] += len(chunks)
    return counts


def rebuild_news_articles(db: Session, *, embedder: Embedder, model: str) -> dict[str, int]:
    """뉴스 벡터를 전부 지우고 현재 DB 기사 전체로 다시 만든다.

    `replace_existing` 과 다른 점은 먼저 통째로 비운다는 것뿐이다. 지금은 없는
    기사의 찌꺼기 조각까지 치우려면 이쪽이어야 한다. 중간에 끊기면 비운 만큼
    사라지므로, 평소 재색인은 `replace_existing` 을 쓴다.
    """
    db.execute(delete(NewsChunk))
    db.commit()
    return index_news_articles(db, embedder=embedder, model=model, replace_existing=True)


def search_news_chunks(
    db: Session,
    query_embedding: list[float],
    *,
    model: str,
    limit: int,
    start: datetime | None = None,
    end: datetime | None = None,
) -> list[dict]:
    """질문 벡터에 가장 가까운 조각을 거리 오름차순으로 돌려준다.

    전수 비교다. 6,568개를 모두 재도 13ms 라 근사 색인(HNSW)이 벌 것이 없고,
    근사라서 정답을 놓칠 위험만 생긴다. 10만 개를 넘어 메모리가 부담이 되면
    `sqlite-vec` 확장을 이 테이블에 얹는다(ADR-0037).

    거리는 chroma 기본값과 같은 제곱 L2 다. 정렬 기준을 바꾸지 않으려고 맞췄다.

    `model` 로 거르는 것은 꼭 필요하다. 임베딩 모델을 바꾸면 기사 단위로 다시
    색인되는데, 그동안은 옛 모델 벡터와 새 모델 벡터가 섞여 있다. 차원이 다르면
    reshape 가 터지고, 차원이 같아도 다른 모델끼리의 거리는 뜻이 없다.
    """
    statement = select(NewsChunk.article_id, NewsChunk.chunk_index, NewsChunk.embedding).where(
        NewsChunk.embedding_model == model
    )
    if start is not None and end is not None:
        statement = statement.join(NewsArticle, NewsArticle.id == NewsChunk.article_id).where(
            NewsArticle.published_at >= start,
            NewsArticle.published_at < end,
        )
    rows = db.execute(statement).all()
    if not rows:
        return []

    query = np.asarray(query_embedding, dtype=np.float32)
    matrix = np.frombuffer(b"".join(row[2] for row in rows), dtype=np.float32).reshape(
        len(rows), query.size
    )
    # 제곱 L2 = ||m||² - 2·m·q + ||q||². 단위 벡터가 아니어도 맞는 식이다.
    distances = (
        np.einsum("ij,ij->i", matrix, matrix) - 2.0 * (matrix @ query) + float(query @ query)
    )

    if limit >= len(rows):
        order = np.argsort(distances)
    else:
        top = np.argpartition(distances, limit)[:limit]
        order = top[np.argsort(distances[top])]
    return [
        {
            "metadata": {"article_id": int(rows[i][0]), "chunk_index": int(rows[i][1])},
            "distance": float(distances[i]),
        }
        for i in order
    ]
