import json
from datetime import datetime

from fastapi import APIRouter, Cookie, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AgentAlert, ReviewTask, YouTubeCommentAuthor
from app.schemas import AdminLoginRequest, WeeklyPlanRequest, ReviewDecisionRequest
from app.services.operations import sync_operational_state, weekly_content_plan
from app.config import get_settings
from app.services.admin_auth import COOKIE_NAME, is_valid_session, login_response, require_admin
from app.services.collection_queue import list_jobs
from app.timezone import now_kst

router = APIRouter(prefix="/operations", tags=["operations"])


@router.post("/admin/login")
def admin_login(payload: AdminLoginRequest):
    settings = get_settings()
    if not settings.admin_password:
        raise HTTPException(503, "ADMIN_PASSWORD가 설정되지 않았습니다.")
    if payload.password != settings.admin_password:
        raise HTTPException(401, "관리자 인증에 실패했습니다.")
    return login_response(settings)


@router.post("/admin/logout")
def admin_logout():
    from fastapi.responses import Response

    response = Response(content='{"authenticated":false}', media_type="application/json")
    response.delete_cookie(COOKIE_NAME)
    return response


@router.get("/admin/status")
def admin_status(admin_session: str | None = Cookie(default=None)):
    return {"authenticated": is_valid_session(get_settings(), admin_session)}


@router.get("/collection-queue")
def collection_queue():
    return {"jobs": list_jobs()}


def _alert_payload(row: AgentAlert) -> dict:
    return {"id": row.id, "source": row.source, "severity": row.severity, "title": row.title, "message": row.message, "payload": json.loads(row.payload_json), "is_read": row.is_read, "created_at": row.created_at}


def _review_payload(row: ReviewTask) -> dict:
    return {"id": row.id, "target_type": row.target_type, "target_id": row.target_id, "title": row.title, "reason": row.reason, "status": row.status, "payload": json.loads(row.payload_json), "created_at": row.created_at, "reviewed_at": row.reviewed_at, "review_note": row.review_note}


@router.get("/alerts")
def list_alerts(db: Session = Depends(get_db)):
    sync_operational_state(db)
    rows = db.scalars(select(AgentAlert).order_by(AgentAlert.created_at.desc(), AgentAlert.id.desc()).limit(50)).all()
    return [_alert_payload(row) for row in rows]


@router.post("/alerts/{alert_id}/read")
def mark_alert_read(alert_id: int, db: Session = Depends(get_db)):
    row = db.get(AgentAlert, alert_id)
    if row is None:
        raise HTTPException(404, "알림을 찾을 수 없습니다.")
    row.is_read = True
    db.commit()
    return _alert_payload(row)


@router.get("/troubleshooting")
def list_troubleshooting(db: Session = Depends(get_db)):
    sync_operational_state(db)
    rows = db.scalars(
        select(AgentAlert)
        .where(AgentAlert.severity.in_(["warning", "error"]))
        .order_by(AgentAlert.created_at.desc(), AgentAlert.id.desc())
        .limit(50)
    ).all()
    return [_alert_payload(row) for row in rows]


@router.get("/reviews")
def list_reviews(status: str = "pending", db: Session = Depends(get_db)):
    sync_operational_state(db)
    query = select(ReviewTask).order_by(ReviewTask.created_at.desc(), ReviewTask.id.desc())
    if status != "all":
        query = query.where(ReviewTask.status == status)
    return [_review_payload(row) for row in db.scalars(query.limit(100)).all()]


@router.post("/reviews/{review_id}/decision")
def decide_review(review_id: int, payload: ReviewDecisionRequest, db: Session = Depends(get_db), _: bool = Depends(require_admin)):
    status = {"approved": "confirmed", "rejected": "excluded"}.get(payload.status, payload.status)
    if status not in {"confirmed", "excluded", "pending"}:
        raise HTTPException(422, "status는 confirmed, excluded, pending 중 하나여야 합니다.")
    row = db.get(ReviewTask, review_id)
    if row is None:
        raise HTTPException(404, "검토 항목을 찾을 수 없습니다.")
    if row.target_type == "youtube_author" and status != "pending":
        author = db.get(YouTubeCommentAuthor, row.target_id)
        if author is not None:
            author.review_status = status
            author.reviewed_at = now_kst()
            author.review_note = payload.note
    row.status = status
    row.review_note = payload.note
    row.reviewed_at = now_kst() if status != "pending" else None
    db.commit()
    return _review_payload(row)


@router.post("/weekly-plan")
def create_weekly_plan(payload: WeeklyPlanRequest, db: Session = Depends(get_db)):
    return weekly_content_plan(db, get_settings(), days=payload.days)
