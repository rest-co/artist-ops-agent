import json
from datetime import datetime, timezone

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.database import Base
from app.models import (
    WikiChange,
    WikiDocument,
    WikiDocumentLink,
    WikiSnapshot,
)
from app.routers.wiki import get_document_overview
from app.services.wiki_rag import search_document
from app.services.wiki_scraper import DetailLink, ScrapedDocument
from app.services.wiki_service import check_document, sync_detail_links


def test_sync_detail_links_registers_only_five_depth_one_children_without_duplicates():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    links = [
        DetailLink(
            title=f"A아티스트/상세 {index}",
            url=f"https://namu.wiki/w/roy-kim/detail-{index}",
        )
        for index in range(6)
    ]

    with Session(engine) as db:
        parent = WikiDocument(
            id=1,
            name="A아티스트",
            url="https://namu.wiki/w/roy-kim",
        )
        db.add(parent)
        db.commit()

        first = sync_detail_links(db, parent, links, limit=5)
        second = sync_detail_links(db, parent, links, limit=5)

        assert len(first) == 5
        assert [document.id for document in second] == [document.id for document in first]
        assert db.scalar(select(func.count(WikiDocument.id))) == 6
        relations = db.scalars(
            select(WikiDocumentLink).order_by(WikiDocumentLink.child_document_id)
        ).all()
        assert len(relations) == 5
        assert all(relation.depth == 1 for relation in relations)


def test_check_document_fetches_new_detail_document_without_following_grandchildren():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    child_link = DetailLink(
        title="A아티스트/논란 및 사건 사고",
        url="https://namu.wiki/w/roy-kim/controversy",
    )
    grandchild_link = DetailLink(
        title="정준영 단톡방 사건",
        url="https://namu.wiki/w/group-chat-case",
    )
    scraped_by_url = {
        "https://namu.wiki/w/roy-kim": ScrapedDocument(
            "A아티스트",
            {"개요": "대한민국의 가수다."},
            "## 개요\n대한민국의 가수다.",
            "parent-hash",
            [child_link],
        ),
        child_link.url: ScrapedDocument(
            child_link.title,
            {"개요": "논란과 사건 사고를 다룬다."},
            "## 개요\n논란과 사건 사고를 다룬다.",
            "child-hash",
            [grandchild_link],
        ),
    }
    calls = []

    def fake_fetch(url, *_args, **_kwargs):
        calls.append(url)
        return scraped_by_url[url]

    with Session(engine) as db:
        parent = WikiDocument(
            id=1,
            name="A아티스트",
            url="https://namu.wiki/w/roy-kim",
        )
        db.add(parent)
        db.commit()

        result = check_document(db, parent, Settings(), fetcher=fake_fetch)

        assert result["status"] == "baseline_created"
        assert calls == [parent.url, child_link.url]
        assert db.scalar(select(func.count(WikiDocument.id))) == 2
        assert db.scalar(select(func.count(WikiDocumentLink.id))) == 1
        assert db.scalar(select(func.count(WikiSnapshot.id))) == 2


def test_search_parent_document_includes_linked_child_and_document_name():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    def fake_embedder(texts, *_args):
        return [
            [1.0, 0.0] if "문자투표" in text else [0.0, 1.0]
            for text in texts
        ]

    with Session(engine) as db:
        parent = WikiDocument(
            id=1,
            name="A아티스트",
            url="https://namu.wiki/w/roy-kim",
        )
        child = WikiDocument(
            id=2,
            name="A아티스트/논란 및 사건 사고",
            url="https://namu.wiki/w/roy-kim/controversy",
        )
        db.add_all([parent, child])
        db.flush()
        db.add(WikiDocumentLink(parent_document_id=1, child_document_id=2, depth=1))
        db.add_all(
            [
                WikiSnapshot(
                    id=1,
                    document_id=1,
                    collected_at=datetime(2026, 8, 1, tzinfo=timezone.utc),
                    content_hash="parent",
                    sections_json=json.dumps({"개요": "대한민국의 가수다."}, ensure_ascii=False),
                    normalized_content="## 개요\n대한민국의 가수다.",
                ),
                WikiSnapshot(
                    id=2,
                    document_id=2,
                    collected_at=datetime(2026, 8, 2, tzinfo=timezone.utc),
                    content_hash="child",
                    sections_json=json.dumps(
                        {"데뷔오디션": "문자투표 인증 이벤트가 논란이 됐다."},
                        ensure_ascii=False,
                    ),
                    normalized_content="## 데뷔오디션\n문자투표 인증 이벤트가 논란이 됐다.",
                ),
            ]
        )
        db.commit()

        results = search_document(
            db,
            1,
            "문자투표 논란",
            "http://ollama",
            "embedding-model",
            embedder=fake_embedder,
            limit=3,
        )

        assert results[0]["document_id"] == 2
        assert results[0]["document_name"] == "A아티스트/논란 및 사건 사고"
        assert results[0]["section"] == "데뷔오디션"


def test_overview_returns_document_tree_and_change_source_document():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    now = datetime(2026, 8, 2, tzinfo=timezone.utc)

    with Session(engine) as db:
        parent = WikiDocument(
            id=1,
            name="A아티스트",
            url="https://namu.wiki/w/roy-kim",
            last_checked_at=now,
        )
        child = WikiDocument(
            id=2,
            name="A아티스트/논란 및 사건 사고",
            url="https://namu.wiki/w/roy-kim/controversy",
            last_checked_at=now,
        )
        db.add_all([parent, child])
        db.flush()
        db.add(WikiDocumentLink(parent_document_id=1, child_document_id=2, depth=1))
        db.add_all(
            [
                WikiSnapshot(
                    id=10,
                    document_id=1,
                    collected_at=now,
                    content_hash="parent-current",
                    sections_json=json.dumps(
                        {"개요": "가수", "2. 생애": "생애 내용"},
                        ensure_ascii=False,
                    ),
                    normalized_content="parent",
                ),
                WikiSnapshot(
                    id=20,
                    document_id=2,
                    collected_at=datetime(2026, 8, 1, tzinfo=timezone.utc),
                    content_hash="child-previous",
                    sections_json=json.dumps({"1. 개요": "이전"}, ensure_ascii=False),
                    normalized_content="child previous",
                ),
                WikiSnapshot(
                    id=21,
                    document_id=2,
                    collected_at=now,
                    content_hash="child-current",
                    sections_json=json.dumps(
                        {"1. 개요": "현재", "2. 사건": "사건 내용"},
                        ensure_ascii=False,
                    ),
                    normalized_content="child current",
                ),
            ]
        )
        db.add(
            WikiChange(
                document_id=2,
                previous_snapshot_id=20,
                current_snapshot_id=21,
                detected_at=now,
                changes_json="[]",
                summary="논란 문서에 사건 문단이 추가되었습니다.",
                importance="high",
                category="controversy",
                reason="새 사건 추가",
                review_items_json="[]",
                needs_review=True,
                llm_status="success",
            )
        )
        db.commit()

        overview = get_document_overview(1, db)

        assert overview["document_tree"] == {
            "id": 1,
            "name": "A아티스트",
            "url": "https://namu.wiki/w/roy-kim",
            "sections": ["개요", "2. 생애"],
            "children": [
                {
                    "id": 2,
                    "name": "A아티스트/논란 및 사건 사고",
                    "url": "https://namu.wiki/w/roy-kim/controversy",
                    "sections": ["1. 개요", "2. 사건"],
                }
            ],
        }
        assert overview["change_count"] == 1
        assert overview["latest_change"]["document_id"] == 2
        assert overview["latest_change"]["document_name"] == "A아티스트/논란 및 사건 사고"
