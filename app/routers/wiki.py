import json

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import WikiChange, WikiDocument, WikiDocumentLink, WikiSnapshot
from app.schemas import (
    WikiAskRequest,
    WikiChangeOut,
    WikiCheckOut,
    WikiDocumentCreate,
    WikiDocumentOut,
    WikiSnapshotImport,
)
from app.services.collection_guard import control_payload, lock_for
from app.services.collection_queue import enqueue, task_for
from app.services.admin_auth import require_admin
from app.services.wiki_chat import answer_wiki_question
from app.services.wiki_rag import WikiRagError
from app.services.wiki_scraper import WikiFetchError
from app.services.wiki_service import check_document, import_snapshot

router = APIRouter(prefix="/wiki", tags=["wiki"])


def _wiki_control(document: WikiDocument) -> dict:
    return control_payload(
        last_at=document.last_checked_at,
        running=lock_for("wiki").locked(),
        cooldown=True,
    )


@router.post("/documents", response_model=WikiDocumentOut, status_code=201)
def create_document(payload: WikiDocumentCreate, db: Session = Depends(get_db)):
    document = WikiDocument(
        name=payload.name.strip(),
        url=str(payload.url),
        enabled=payload.enabled,
    )
    db.add(document)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "동일한 문서명 또는 URL이 이미 등록되어 있습니다.")
    db.refresh(document)
    return document


@router.get("/documents", response_model=list[WikiDocumentOut])
def list_documents(db: Session = Depends(get_db)):
    return list(db.scalars(select(WikiDocument).order_by(WikiDocument.id)))


@router.get(
    "/overview/{document_id}",
    summary="나무위키 대시보드 요약 조회",
    description="최신 스냅샷과 변경 이력을 바탕으로 대시보드 표시 데이터를 반환합니다.",
)
def get_document_overview(document_id: int, db: Session = Depends(get_db)):
    document = db.get(WikiDocument, document_id)
    if document is None:
        raise HTTPException(404, "등록된 문서를 찾을 수 없습니다.")

    child_documents = list(
        db.scalars(
            select(WikiDocument)
            .join(
                WikiDocumentLink,
                WikiDocumentLink.child_document_id == WikiDocument.id,
            )
            .where(
                WikiDocumentLink.parent_document_id == document_id,
                WikiDocumentLink.depth == 1,
            )
            .order_by(WikiDocument.name)
        )
    )
    family_documents = [document, *child_documents]
    family_ids = [item.id for item in family_documents]
    latest_snapshots: dict[int, WikiSnapshot] = {}
    for item in family_documents:
        snapshot = db.scalar(
            select(WikiSnapshot)
            .where(WikiSnapshot.document_id == item.id)
            .order_by(WikiSnapshot.collected_at.desc(), WikiSnapshot.id.desc())
            .limit(1)
        )
        if snapshot is not None:
            latest_snapshots[item.id] = snapshot

    latest_snapshot = latest_snapshots.get(document_id)
    previous_snapshot = db.scalar(
        select(WikiSnapshot)
        .where(WikiSnapshot.document_id == document_id)
        .order_by(WikiSnapshot.collected_at.desc(), WikiSnapshot.id.desc())
        .offset(1)
        .limit(1)
    )
    latest_change_row = db.execute(
        select(WikiChange, WikiDocument.name)
        .join(WikiDocument, WikiChange.document_id == WikiDocument.id)
        .where(WikiChange.document_id.in_(family_ids))
        .order_by(WikiChange.detected_at.desc(), WikiChange.id.desc())
        .limit(1)
    ).first()
    latest_change = latest_change_row[0] if latest_change_row else None
    latest_change_document_name = latest_change_row[1] if latest_change_row else None
    change_count = db.scalar(
        select(func.count(WikiChange.id)).where(WikiChange.document_id.in_(family_ids))
    )
    important_count = db.scalar(
        select(func.count(WikiChange.id)).where(
            WikiChange.document_id.in_(family_ids),
            WikiChange.importance == "high",
        )
    )

    def tree_node(item: WikiDocument) -> dict:
        snapshot = latest_snapshots.get(item.id)
        sections = json.loads(snapshot.sections_json) if snapshot else {}
        return {
            "id": item.id,
            "name": item.name,
            "url": item.url,
            "sections": list(sections),
        }

    document_tree = {
        **tree_node(document),
        "children": [tree_node(item) for item in child_documents],
    }
    root_sections = (
        json.loads(latest_snapshot.sections_json) if latest_snapshot else {}
    )
    summary_parts = [
        {"section": heading, "content": body[:180].rstrip() + ("…" if len(body) > 180 else "")}
        for heading, body in list(root_sections.items())[:3]
    ]

    return {
        "document": {
            "id": document.id,
            "name": document.name,
            "url": document.url,
            "enabled": document.enabled,
        },
        "status": (
            "review_required"
            if latest_change and latest_change.needs_review
            else "monitoring"
            if latest_snapshot
            else "baseline_required"
        ),
        "last_checked_at": document.last_checked_at,
        "current_snapshot_at": (
            latest_snapshot.collected_at if latest_snapshot else None
        ),
        "previous_snapshot_at": (
            previous_snapshot.collected_at if previous_snapshot else None
        ),
        "collection_control": _wiki_control(document),
        "baseline_created_at": (
            latest_snapshot.collected_at if latest_snapshot else None
        ),
        "document_tree": document_tree,
        "summary_sections": summary_parts,
        "change_count": change_count or 0,
        "important_change_count": important_count or 0,
        "latest_change": (
            {
                "id": latest_change.id,
                "document_id": latest_change.document_id,
                "document_name": latest_change_document_name,
                "detected_at": latest_change.detected_at,
                "summary": latest_change.summary,
                "importance": latest_change.importance,
                "needs_review": latest_change.needs_review,
                "review_items": json.loads(latest_change.review_items_json),
            }
            if latest_change
            else None
        ),
    }


@router.post("/check/{document_id}")
def run_check(
    document_id: int,
    db: Session = Depends(get_db),
    _: bool = Depends(require_admin),
):
    document = db.get(WikiDocument, document_id)
    if document is None:
        raise HTTPException(404, "등록된 문서를 찾을 수 없습니다.")
    label, task = task_for("wiki", document_id=document_id)
    return enqueue("wiki", label, task)


@router.post("/import/{document_id}", response_model=WikiCheckOut)
def import_document_snapshot(
    document_id: int,
    payload: WikiSnapshotImport,
    db: Session = Depends(get_db),
):
    document = db.get(WikiDocument, document_id)
    if document is None:
        raise HTTPException(404, "등록된 문서를 찾을 수 없습니다.")
    try:
        return import_snapshot(
            db, document, get_settings(), payload.sections
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc


@router.post("/ask")
def ask_wiki(payload: WikiAskRequest, db: Session = Depends(get_db)):
    question = payload.question.strip()
    if not question:
        raise HTTPException(422, "질문을 입력해 주세요.")
    try:
        return answer_wiki_question(
            db,
            payload.document_id,
            question,
            get_settings(),
        )
    except (WikiRagError, RuntimeError) as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/changes", response_model=list[WikiChangeOut])
def list_changes(document_id: int | None = None, db: Session = Depends(get_db)):
    query = (
        select(WikiChange, WikiDocument.name)
        .join(WikiDocument, WikiChange.document_id == WikiDocument.id)
        .order_by(WikiChange.detected_at.desc(), WikiChange.id.desc())
    )
    if document_id is not None:
        query = query.where(WikiChange.document_id == document_id)
    rows = db.execute(query).all()
    return [
        WikiChangeOut(
            id=change.id,
            document_id=change.document_id,
            document_name=name,
            detected_at=change.detected_at,
            changes=json.loads(change.changes_json),
            summary=change.summary,
            importance=change.importance,
            category=change.category,
            reason=change.reason,
            needs_review=change.needs_review,
            review_items=json.loads(change.review_items_json),
            llm_status=change.llm_status,
        )
        for change, name in rows
    ]
