import json

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.database import Base
from app.models import WikiChunk, WikiDocument, WikiSnapshot
from app.services.wiki_rag import index_snapshot, search_document


def fake_embedder(texts, _base_url, _model):
    return [
        [1.0, 0.0] if "군" in text or "복무" in text or "군" in text else [0.0, 1.0]
        for text in texts
    ]


def build_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return Session(engine)


def test_index_snapshot_persists_chunks_once():
    with build_db() as db:
        document = WikiDocument(name="A아티스트", url="https://example.com/wiki")
        db.add(document)
        db.flush()
        snapshot = WikiSnapshot(
            document_id=document.id,
            content_hash="a" * 64,
            sections_json=json.dumps(
                {"군 복무": "군에서 복무했다.", "학력": "휘문중학교를 졸업했다."},
                ensure_ascii=False,
            ),
            normalized_content="content",
        )
        db.add(snapshot)
        db.commit()

        first = index_snapshot(
            db,
            document,
            snapshot,
            "http://ollama",
            "embedding-model",
            embedder=fake_embedder,
        )
        second = index_snapshot(
            db,
            document,
            snapshot,
            "http://ollama",
            "embedding-model",
            embedder=fake_embedder,
        )

        assert first == 2
        assert second == 2
        assert db.scalar(select(func.count(WikiChunk.id))) == 2


def test_search_document_returns_ranked_source_metadata():
    with build_db() as db:
        document = WikiDocument(name="A아티스트", url="https://example.com/wiki")
        db.add(document)
        db.flush()
        snapshot = WikiSnapshot(
            document_id=document.id,
            content_hash="b" * 64,
            sections_json=json.dumps(
                {"군 복무": "군에서 복무했다.", "학력": "대학교 학력 정보다."},
                ensure_ascii=False,
            ),
            normalized_content="content",
        )
        db.add(snapshot)
        db.commit()
        index_snapshot(
            db,
            document,
            snapshot,
            "http://ollama",
            "embedding-model",
            embedder=fake_embedder,
        )

        results = search_document(
            db,
            document.id,
            "군 복무 내용 있어?",
            "http://ollama",
            "embedding-model",
            embedder=fake_embedder,
            limit=2,
        )

        assert results[0]["section"] == "군 복무"
        assert results[0]["content"] == "군에서 복무했다."
        assert results[0]["snapshot_id"] == snapshot.id
        assert results[0]["collected_at"] is not None
