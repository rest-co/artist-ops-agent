import json
import hashlib
from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import WikiChange, WikiDocument, WikiDocumentLink, WikiSnapshot
from app.services.ollama import analyze_changes
from app.services.wiki_diff import compare_sections
from app.services.wiki_rag import index_snapshot
from app.services.wiki_scraper import fetch_wiki_document
from app.services.wiki_scraper import DetailLink, ScrapedDocument, normalize_text
from app.timezone import now_kst


def build_imported_document(
    title: str, sections: dict[str, str]
) -> ScrapedDocument:
    cleaned = {
        normalize_text(heading): normalize_text(body)
        for heading, body in sections.items()
        if normalize_text(heading) and normalize_text(body)
    }
    if not cleaned:
        raise ValueError("저장할 문단 내용이 없습니다.")
    normalized_content = "\n\n".join(
        f"## {heading}\n{body}" for heading, body in cleaned.items()
    )
    content_hash = hashlib.sha256(normalized_content.encode("utf-8")).hexdigest()
    return ScrapedDocument(title, cleaned, normalized_content, content_hash)


def sync_detail_links(
    db: Session,
    parent: WikiDocument,
    links: list[DetailLink],
    limit: int = 10,
) -> list[WikiDocument]:
    """발견된 상세 링크를 독립 문서와 깊이 1 관계로 동기화한다.

    URL 또는 문서명이 이미 있으면 기존 문서를 재사용하고, 부모당 처리 개수를
    제한해 외부 문서 수집 범위를 예측 가능하게 유지한다.
    """
    children: list[WikiDocument] = []
    for link in links[:limit]:
        child = db.scalar(
            select(WikiDocument).where(
                or_(WikiDocument.url == link.url, WikiDocument.name == link.title)
            )
        )
        if child is None:
            child = WikiDocument(name=link.title, url=link.url, enabled=True)
            db.add(child)
            db.flush()
        if child.id == parent.id:
            continue

        relation = db.scalar(
            select(WikiDocumentLink).where(
                WikiDocumentLink.parent_document_id == parent.id,
                WikiDocumentLink.child_document_id == child.id,
            )
        )
        if relation is None:
            db.add(
                WikiDocumentLink(
                    parent_document_id=parent.id,
                    child_document_id=child.id,
                    depth=1,
                )
            )
        children.append(child)
    db.commit()
    return children


def save_and_compare(
    db: Session,
    document: WikiDocument,
    settings: Settings,
    scraped: ScrapedDocument,
) -> dict:
    """수집 결과를 저장하고 직전 스냅샷과 비교해 변경 기록을 만든다.

    동일 해시는 확인 시각만 갱신한다. 최초 스냅샷은 비교 대상이 없으므로 변경이
    아니라 기준선으로 저장한다.
    """
    previous = db.scalar(
        select(WikiSnapshot)
        .where(WikiSnapshot.document_id == document.id)
        .order_by(WikiSnapshot.collected_at.desc(), WikiSnapshot.id.desc())
        .limit(1)
    )
    document.last_checked_at = now_kst()

    if previous and previous.content_hash == scraped.content_hash:
        db.commit()
        return {
            "document_id": document.id,
            "document_name": document.name,
            "status": "unchanged",
            "snapshot_id": previous.id,
            "changed": False,
            "summary": "이전 확인 이후 변경사항이 없습니다.",
            "review_items": [],
        }

    snapshot = WikiSnapshot(
        document_id=document.id,
        content_hash=scraped.content_hash,
        sections_json=json.dumps(scraped.sections, ensure_ascii=False),
        normalized_content=scraped.normalized_content,
    )
    db.add(snapshot)
    db.flush()

    if previous is None:
        db.commit()
        return {
            "document_id": document.id,
            "document_name": document.name,
            "status": "baseline_created",
            "snapshot_id": snapshot.id,
            "changed": False,
            "summary": "최초 기준 문서가 저장되었습니다.",
            "review_items": [],
        }

    previous_sections = json.loads(previous.sections_json)
    changes = compare_sections(previous_sections, scraped.sections)
    provider, base_url, model = settings.generation_endpoint(settings.ollama_model)
    analysis = analyze_changes(
        changes,
        base_url,
        model,
        provider=provider,
    )
    change = WikiChange(
        document_id=document.id,
        previous_snapshot_id=previous.id,
        current_snapshot_id=snapshot.id,
        changes_json=json.dumps(changes, ensure_ascii=False),
        summary=analysis["summary"],
        importance=analysis.get("importance", "unknown"),
        category=analysis.get("category", "other"),
        reason=analysis.get("reason", ""),
        needs_review=bool(analysis.get("needs_review", False)),
        review_items_json=json.dumps(
            analysis.get("review_items", []), ensure_ascii=False
        ),
        llm_status=analysis.get("llm_status", "unknown"),
    )
    db.add(change)
    db.commit()
    db.refresh(change)
    return {
        "document_id": document.id,
        "document_name": document.name,
        "status": "changed",
        "snapshot_id": snapshot.id,
        "changed": True,
        "change_id": change.id,
        "summary": change.summary,
        "importance": change.importance,
        "needs_review": change.needs_review,
        "review_items": json.loads(change.review_items_json),
    }


def index_latest_snapshot(
    db: Session,
    document: WikiDocument,
    settings: Settings,
    result: dict,
) -> dict:
    if result["status"] in {"baseline_created", "changed"}:
        snapshot = db.get(WikiSnapshot, result["snapshot_id"])
        if snapshot is None:
            raise RuntimeError("최신 위키 스냅샷을 찾을 수 없습니다.")
        index_snapshot(
            db,
            document,
            snapshot,
            settings.ollama_base_url,
            settings.ollama_embedding_model,
        )
    return result


def check_document(
    db: Session,
    document: WikiDocument,
    settings: Settings,
    *,
    fetcher=fetch_wiki_document,
) -> dict:
    """문서와 직접 연결된 상세 문서를 수집하되 링크 깊이를 1로 제한한다."""
    scraped = fetcher(
        document.url,
        settings.wiki_user_agent,
        settings.wiki_request_timeout_seconds,
        settings.wiki_respect_robots,
    )
    result = index_latest_snapshot(
        db, document, settings, save_and_compare(db, document, settings, scraped)
    )

    # 이미 다른 문서의 자식인 대상에서는 링크를 다시 발견하지 않는다. 이 경계가
    # 자식 → 손자 재귀 수집을 막아 전체 수집 깊이를 1로 유지한다.
    is_linked_child = db.scalar(
        select(WikiDocumentLink.id)
        .where(WikiDocumentLink.child_document_id == document.id)
        .limit(1)
    )
    if is_linked_child is not None:
        return result

    children = sync_detail_links(db, document, scraped.detail_links, limit=10)
    linked_results = []
    for child in children:
        child_scraped = fetcher(
            child.url,
            settings.wiki_user_agent,
            settings.wiki_request_timeout_seconds,
            settings.wiki_respect_robots,
        )
        linked_results.append(
            index_latest_snapshot(
                db,
                child,
                settings,
                save_and_compare(db, child, settings, child_scraped),
            )
        )
    result["linked_documents"] = linked_results
    return result


def import_snapshot(
    db: Session,
    document: WikiDocument,
    settings: Settings,
    sections: dict[str, str],
) -> dict:
    scraped = build_imported_document(document.name, sections)
    return index_latest_snapshot(
        db, document, settings, save_and_compare(db, document, settings, scraped)
    )
