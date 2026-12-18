import json
import math
import re
from collections.abc import Callable, Iterable

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import WikiChunk, WikiDocument, WikiDocumentLink, WikiSnapshot
from app.services.ollama import request_timeout, retry_transient
from app.services.wiki_content import strip_site_boilerplate


def _split_long_text(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    sentences = [item.strip() for item in re.split(r"(?<=[.!?。！？])\s+", text) if item.strip()]
    parts: list[str] = []
    current = ""
    for sentence in sentences or [text]:
        if len(sentence) > max_chars:
            if current:
                parts.append(current)
                current = ""
            parts.extend(
                sentence[start : start + max_chars]
                for start in range(0, len(sentence), max_chars)
            )
        elif not current:
            current = sentence
        elif len(current) + 1 + len(sentence) <= max_chars:
            current += " " + sentence
        else:
            parts.append(current)
            current = sentence
    if current:
        parts.append(current)
    return parts


def build_chunks(sections: dict[str, str], max_chars: int = 700) -> list[dict]:
    chunks: list[dict] = []
    for section, body in sections.items():
        paragraphs = [item.strip() for item in re.split(r"\n\s*\n", body) if item.strip()]
        for paragraph in paragraphs:
            for content in _split_long_text(paragraph, max_chars):
                chunks.append(
                    {
                        "section": section,
                        "content": content,
                        "chunk_index": len(chunks),
                    }
                )
    return chunks


def cosine_similarity(left: Iterable[float], right: Iterable[float]) -> float:
    left_values = list(left)
    right_values = list(right)
    if len(left_values) != len(right_values) or not left_values:
        return 0.0
    dot = sum(a * b for a, b in zip(left_values, right_values))
    left_norm = math.sqrt(sum(value * value for value in left_values))
    right_norm = math.sqrt(sum(value * value for value in right_values))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


def _tokens(text: str) -> set[str]:
    return {
        token.lower()
        for token in re.findall(r"[0-9A-Za-z가-힣]+", text)
        if len(token) > 1
    }


def keyword_similarity(query: str, section: str, content: str) -> float:
    query_tokens = _tokens(query)
    if not query_tokens:
        return 0.0
    target = f"{section} {content}".lower()
    matched = sum(1 for token in query_tokens if token in target)
    return matched / len(query_tokens)


def _is_recent_release_query(query: str) -> bool:
    lowered = query.lower()
    return any(marker in lowered for marker in ("최근", "최신", "마지막")) and any(
        marker in lowered for marker in ("발매", "곡", "음반", "앨범", "싱글")
    )


def _latest_release_date(section: str, content: str) -> int:
    target = f"{section} {content}".lower()
    if not any(
        marker in target for marker in ("발매", "디지털 싱글", "정규", "미니", "앨범", "음반")
    ):
        return 0
    matches = [
        *re.findall(r"(20\d{2})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일", target),
        *re.findall(r"(20\d{2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(\d{1,2})", target),
    ]
    valid_dates = [
        int(year) * 10_000 + int(month) * 100 + int(day)
        for year, month, day in matches
        if 1 <= int(month) <= 12 and 1 <= int(day) <= 31
    ]
    return max(valid_dates, default=0)


def hybrid_search(
    query: str,
    query_embedding: list[float],
    chunks: list[dict],
    limit: int = 5,
    vector_weight: float = 0.7,
) -> list[dict]:
    """벡터 의미 유사도와 명시적 키워드 일치를 결합해 청크를 정렬한다."""
    ranked = []
    for chunk in chunks:
        content = strip_site_boilerplate(chunk.get("content", ""))
        if not content:
            continue
        vector_score = max(
            0.0, cosine_similarity(query_embedding, chunk.get("embedding", []))
        )
        keyword_score = keyword_similarity(
            query, chunk.get("section", ""), content
        )
        item = dict(chunk)
        item["content"] = content
        item["vector_score"] = round(vector_score, 6)
        item["keyword_score"] = round(keyword_score, 6)
        item["score"] = round(
            vector_weight * vector_score + (1 - vector_weight) * keyword_score,
            6,
        )
        ranked.append(item)
    if _is_recent_release_query(query):
        return sorted(
            ranked,
            key=lambda item: (
                _latest_release_date(
                    item.get("section", ""), item.get("content", "")
                ),
                item["score"],
            ),
            reverse=True,
        )[:limit]
    return sorted(ranked, key=lambda item: item["score"], reverse=True)[:limit]


class WikiRagError(RuntimeError):
    pass


Embedder = Callable[[list[str], str, str], list[list[float]]]


def embed_texts(
    texts: list[str],
    base_url: str,
    model: str,
    timeout: int = 120,
    batch_size: int = 16,
) -> list[list[float]]:
    """청크를 나눠 임베딩한다.

    문서 하나의 청크를 한 번에 보내면 요청이 timeout에 걸린다. 배치마다 반환
    개수를 검증해 부분 응답이 그대로 저장되지 않도록 한다.
    """
    if not texts:
        return []
    embeddings: list[list[float]] = []
    for start in range(0, len(texts), batch_size):
        batch = texts[start : start + batch_size]

        def call(batch: list[str] = batch) -> list[list[float]]:
            try:
                response = httpx.post(
                    f"{base_url.rstrip('/')}/api/embed",
                    json={"model": model, "input": batch},
                    timeout=request_timeout(timeout),
                )
                response.raise_for_status()
                return response.json()["embeddings"]
            except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
                raise WikiRagError(f"Ollama 임베딩 생성 실패: {exc}") from exc

        # 색인은 수백 건을 연달아 부른다. 한 배치의 일시적 실패로 전체가 멈추지
        # 않도록 생성 쪽과 같은 재시도를 건다(2026-10-01에 timeout으로 멈췄다).
        part = retry_transient(call, what="Ollama 임베딩")
        if len(part) != len(batch) or any(not vector for vector in part):
            raise WikiRagError("Ollama가 올바른 개수의 임베딩을 반환하지 않았습니다.")
        embeddings.extend(part)
    return embeddings


def index_snapshot(
    db: Session,
    document: WikiDocument,
    snapshot: WikiSnapshot,
    base_url: str,
    model: str,
    embedder: Embedder = embed_texts,
) -> int:
    """스냅샷을 문단 청크로 임베딩하며 기존 색인은 다시 만들지 않는다."""
    existing_count = db.scalar(
        select(func.count(WikiChunk.id)).where(WikiChunk.snapshot_id == snapshot.id)
    ) or 0
    if existing_count:
        return existing_count

    sections = json.loads(snapshot.sections_json)
    chunks = build_chunks(sections)
    if not chunks:
        raise WikiRagError("색인할 문서 청크가 없습니다.")
    inputs = [f"문단: {item['section']}\n내용: {item['content']}" for item in chunks]
    embeddings = embedder(inputs, base_url, model)
    if len(embeddings) != len(chunks):
        raise WikiRagError("청크 수와 임베딩 수가 일치하지 않습니다.")

    for item, embedding in zip(chunks, embeddings):
        db.add(
            WikiChunk(
                document_id=document.id,
                snapshot_id=snapshot.id,
                section=item["section"],
                content=item["content"],
                chunk_index=item["chunk_index"],
                embedding_json=json.dumps(embedding),
                embedding_model=model,
            )
        )
    db.commit()
    return len(chunks)


def search_document(
    db: Session,
    document_id: int,
    query: str,
    base_url: str,
    model: str,
    embedder: Embedder = embed_texts,
    limit: int = 5,
) -> list[dict]:
    """현재 문서와 직접 연결된 자식 문서의 최신 스냅샷을 검색한다.

    자식 문서 ID를 직접 넘기면 그 문서에는 자식 관계가 없으므로 해당 문서만
    검색한다. 결과에는 답변 근거 추적을 위한 실제 문서명과 스냅샷 시각을 남긴다.
    """
    document = db.get(WikiDocument, document_id)
    if document is None:
        raise WikiRagError("등록된 문서를 찾을 수 없습니다.")

    child_ids = list(
        db.scalars(
            select(WikiDocumentLink.child_document_id).where(
                WikiDocumentLink.parent_document_id == document_id,
                WikiDocumentLink.depth == 1,
            )
        )
    )
    documents = list(
        db.scalars(
            select(WikiDocument).where(WikiDocument.id.in_([document_id, *child_ids]))
        )
    )
    documents_by_id = {item.id: item for item in documents}
    snapshots: list[WikiSnapshot] = []
    for item in documents:
        snapshot = db.scalar(
            select(WikiSnapshot)
            .where(WikiSnapshot.document_id == item.id)
            .order_by(WikiSnapshot.collected_at.desc(), WikiSnapshot.id.desc())
            .limit(1)
        )
        if snapshot is not None:
            snapshots.append(snapshot)
            index_snapshot(db, item, snapshot, base_url, model, embedder)

    if not any(snapshot.document_id == document_id for snapshot in snapshots):
        raise WikiRagError("검색할 문서 스냅샷이 없습니다.")

    snapshots_by_id = {snapshot.id: snapshot for snapshot in snapshots}
    rows = db.scalars(
        select(WikiChunk)
        .where(WikiChunk.snapshot_id.in_(snapshots_by_id))
        .order_by(WikiChunk.document_id, WikiChunk.chunk_index)
    ).all()
    query_embedding = embedder([query], base_url, model)[0]
    candidates = [
        {
            "id": row.id,
            "document_id": row.document_id,
            "document_name": documents_by_id[row.document_id].name,
            "snapshot_id": row.snapshot_id,
            "section": row.section,
            "content": row.content,
            "embedding": json.loads(row.embedding_json),
            "collected_at": snapshots_by_id[row.snapshot_id].collected_at.isoformat(),
        }
        for row in rows
    ]
    results = hybrid_search(query, query_embedding, candidates, limit=limit)
    for item in results:
        item.pop("embedding", None)
    return results
