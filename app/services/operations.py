import json
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    AgentAlert,
    NewsRun,
    ReviewTask,
    YouTubeCollectionRun,
    YouTubeCommentAuthor,
    WikiChange,
    WikiDocument,
)
from app.services.ollama import chat
from app.timezone import now_kst


def _now() -> datetime:
    return now_kst()


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _alert(db: Session, *, source: str, severity: str, title: str, message: str, key: str, payload: dict) -> None:
    if db.scalar(select(AgentAlert).where(AgentAlert.dedupe_key == key)):
        return
    db.add(AgentAlert(source=source, severity=severity, title=title, message=message, dedupe_key=key, payload_json=_json(payload)))


def _review(db: Session, *, target_type: str, target_id: str, title: str, reason: str, payload: dict) -> None:
    exists = db.scalar(select(ReviewTask).where(ReviewTask.target_type == target_type, ReviewTask.target_id == target_id))
    if exists is None:
        db.add(ReviewTask(target_type=target_type, target_id=target_id, title=title, reason=reason, payload_json=_json(payload)))


def sync_operational_state(db: Session) -> None:
    """Create idempotent alerts and review tasks from already stored results."""
    changes = db.scalars(select(WikiChange).where(WikiChange.needs_review.is_(True))).all()
    for latest_change in changes:
        document = db.get(WikiDocument, latest_change.document_id)
        _alert(db, source="wiki", severity="warning", title="나무위키 검토 필요", message=latest_change.summary, key=f"wiki-change:{latest_change.id}", payload={"change_id": latest_change.id, "document_id": latest_change.document_id})
        if "로컬 LLM 분석을 완료하지 못해" in (latest_change.reason or ""):
            _alert(db, source="wiki", severity="error", title="나무위키 LLM 분석 실패", message=latest_change.reason, key=f"wiki-fallback:{latest_change.id}", payload={"change_id": latest_change.id})
        _review(db, target_type="wiki_change", target_id=str(latest_change.id), title=f"{document.name if document else '문서'} 변경 검토", reason=latest_change.reason or latest_change.summary, payload={"change_id": latest_change.id, "review_items": json.loads(latest_change.review_items_json)})

    latest_news = db.scalar(select(NewsRun).where(NewsRun.status == "completed").order_by(NewsRun.completed_at.desc(), NewsRun.id.desc()))
    if latest_news is not None:
        _alert(db, source="news", severity="info", title="뉴스 수집 완료", message=f"{latest_news.saved_count}건 저장, {latest_news.summarized_count}건 요약 완료", key=f"news-run:{latest_news.id}", payload={"run_id": latest_news.id})

    latest_youtube = db.scalar(select(YouTubeCollectionRun).where(YouTubeCollectionRun.status == "completed").order_by(YouTubeCollectionRun.completed_at.desc(), YouTubeCollectionRun.id.desc()))
    if latest_youtube is not None:
        _alert(db, source="youtube", severity="info", title="YouTube 수집 완료", message=f"댓글 {latest_youtube.saved_count}건 저장, {latest_youtube.analyzed_count}건 분석 완료", key=f"youtube-run:{latest_youtube.id}", payload={"run_id": latest_youtube.id, "scope": latest_youtube.scope})

    flagged = db.scalars(select(YouTubeCommentAuthor).where(YouTubeCommentAuthor.review_status.in_(["watch", "review_required"]))).all()
    for author in flagged:
        _review(db, target_type="youtube_author", target_id=author.author_channel_id, title=f"YouTube 계정 검토: {author.latest_display_name}", reason=f"악성 의심 댓글 {author.suspected_abusive_count}건", payload={"author_channel_id": author.author_channel_id, "display_name": author.latest_display_name})
    db.commit()


def weekly_content_plan(db: Session, settings, days: int = 7) -> dict:
    since = _now() - timedelta(days=days)
    news_runs = db.scalars(select(NewsRun).where(NewsRun.completed_at >= since).order_by(NewsRun.completed_at.desc())).all()
    youtube_runs = db.scalars(select(YouTubeCollectionRun).where(YouTubeCollectionRun.completed_at >= since, YouTubeCollectionRun.status == "completed").order_by(YouTubeCollectionRun.completed_at.desc())).all()
    changes = db.scalars(select(WikiChange).where(WikiChange.detected_at >= since).order_by(WikiChange.detected_at.desc())).all()
    context = {
        "news": [{"run_id": r.id, "saved": r.saved_count, "summarized": r.summarized_count} for r in news_runs],
        "youtube": [{"scope": r.scope, "saved": r.saved_count, "analyzed": r.analyzed_count} for r in youtube_runs],
        "wiki_changes": [{"id": c.id, "summary": c.summary, "importance": c.importance} for c in changes],
    }
    counts = {"news_runs": len(news_runs), "youtube_runs": len(youtube_runs), "wiki_changes": len(changes)}
    fallback = {"title": "이번 주 콘텐츠 운영 기획", "ideas": [{"title": "최근 반응 기반 후속 콘텐츠", "reason": f"최근 {days}일 수집 데이터에서 주제를 선정해 검토하세요.", "evidence": context}], "period_days": days, "source_counts": counts}
    provider, base_url, model = settings.generation_endpoint(settings.ollama_model)
    try:
        options = {"json_format": True, "timeout": 120}
        if provider != "ollama":
            options["provider"] = provider
        response = chat(base_url, model, [{"role": "system", "content": "최근 운영 데이터만 근거로 한국어 콘텐츠 기획안을 JSON으로 작성하세요. 형식: {title:string, ideas:[{title:string, reason:string, evidence:array}]} 근거 없는 사실과 수치를 만들지 마세요."}, {"role": "user", "content": _json(context)}], **options)
        result = json.loads(response["message"]["content"])
        result["period_days"] = days
        result["source_counts"] = counts
        return result
    except (RuntimeError, KeyError, TypeError, ValueError):
        return fallback
