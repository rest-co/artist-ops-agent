import json
from collections import Counter
from datetime import datetime, time
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import (
    YouTubeComment,
    YouTubeCommentAuthor,
    YouTubeCollectionRun,
    ReviewTask,
    YouTubeVideo,
    YouTubeVideoMetric,
)
from app.services.collection_guard import control_payload
from app.services.collection_queue import enqueue, task_for, youtube_all_task
from app.services.admin_auth import require_admin
from app.services.operations import sync_operational_state
from app.services.youtube_analysis import ATTACK_ABUSE_TYPES
from app.timezone import as_kst


router = APIRouter(prefix="/youtube", tags=["youtube"])


def _configured(settings) -> bool:
    return bool(settings.youtube_api_key and settings.youtube_channel_url)


def _collection_control(db: Session, scope: str) -> dict:
    latest = db.scalar(
        select(YouTubeCollectionRun)
        .where(YouTubeCollectionRun.scope == scope)
        .order_by(YouTubeCollectionRun.started_at.desc(), YouTubeCollectionRun.id.desc())
    )
    completed = db.scalar(
        select(YouTubeCollectionRun)
        .where(
            YouTubeCollectionRun.scope == scope,
            YouTubeCollectionRun.status == "completed",
        )
        .order_by(YouTubeCollectionRun.completed_at.desc(), YouTubeCollectionRun.id.desc())
    )
    return control_payload(
        last_at=completed.completed_at if completed else None,
        running=bool(latest and latest.status == "running"),
        cooldown=True,
    )


def _distribution(comments, field: str) -> dict[str, int]:
    counts = Counter(getattr(comment, field) or "unclassified" for comment in comments)
    return dict(counts)


def _format_label(video_format: str) -> str:
    return {"shorts": "Shorts 추정", "video": "일반 영상", "unknown": "유형 미분류"}.get(video_format, "유형 미분류")


def _keyword_summary(comments, limit: int = 12) -> list[dict]:
    counts = Counter()
    for comment in comments:
        try:
            keywords = json.loads(comment.keywords_json or "[]")
        except (TypeError, ValueError):
            keywords = []
        unique_keywords = list(
            dict.fromkeys(
                keyword for keyword in keywords if isinstance(keyword, str)
            )
        )
        counts.update(unique_keywords)
    denominator = len(comments) or 1
    return [
        {
            "keyword": keyword,
            "comment_count": count,
            "comment_ratio": round(count / denominator, 4),
        }
        for keyword, count in counts.most_common(limit)
    ]


def _comment_payload(comment: YouTubeComment) -> dict:
    return {
        "comment_id": comment.comment_id,
        "author_display_name": comment.author_display_name,
        "author_channel_id": comment.author_channel_id,
        "text": comment.text,
        "like_count": comment.like_count,
        "published_at": comment.published_at,
        "sentiment": comment.sentiment,
        "category": comment.category,
        "risk_level": comment.risk_level,
        "abuse_type": comment.abuse_type,
        "confidence": comment.confidence,
    }


def _format_overview(db: Session, video_format: str, videos: list[YouTubeVideo]) -> dict | None:
    if not videos:
        return None
    representative = next((video for video in videos if video.monitoring_status == "active"), videos[0])
    video_ids = [representative.video_id]
    comments = db.scalars(
        select(YouTubeComment)
        .where(YouTubeComment.video_id.in_(video_ids))
        .order_by(YouTubeComment.published_at.desc())
    ).all()
    now_seoul = datetime.now(ZoneInfo("Asia/Seoul"))
    today_start = datetime.combine(now_seoul.date(), time.min)
    today_count = sum(
        today_start <= (comment.published_at.replace(tzinfo=None) if comment.published_at.tzinfo else comment.published_at) <= now_seoul.replace(tzinfo=None)
        for comment in comments
    )
    return {
        "video_format": video_format,
        "format_label": _format_label(video_format),
        "video_count": len(videos),
        "last_collected_at": representative.last_comment_collected_at,
        "video": {
            "video_id": representative.video_id,
            "title": representative.title,
            "url": f"https://www.youtube.com/watch?v={representative.video_id}",
            "thumbnail_url": representative.thumbnail_url,
            "published_at": representative.published_at,
            "format_label": _format_label(video_format),
            "is_active": representative.monitoring_status == "active",
        },
        "comment_count": len(comments),
        "today_comment_count": today_count,
        "sentiments": _distribution(comments, "sentiment"),
        "categories": _distribution(comments, "category"),
        "keywords": _keyword_summary(comments),
        "reaction_comments": _reaction_comment_evidence(comments),
        "recent_comments": [_comment_payload(comment) for comment in comments[:12]],
    }


def _reaction_comment_evidence(comments, limit: int = 10) -> dict[str, dict[str, list[dict]]]:
    evidence = {"sentiment": {}, "category": {}}
    for comment in comments:
        for field in evidence:
            value = getattr(comment, field) or "unclassified"
            matches = evidence[field].setdefault(value, [])
            if len(matches) < limit:
                matches.append(_comment_payload(comment))
    return evidence


def _author_evidence(db: Session, author_channel_id: str, limit: int = 3) -> list[dict]:
    rows = db.execute(
        select(YouTubeComment, YouTubeVideo)
        .join(YouTubeVideo, YouTubeVideo.video_id == YouTubeComment.video_id)
        .where(
            YouTubeComment.author_channel_id == author_channel_id,
            YouTubeComment.abuse_type.in_(ATTACK_ABUSE_TYPES),
        )
        .order_by(
            case(
                (YouTubeComment.risk_level == "high", 3),
                (YouTubeComment.risk_level == "medium", 2),
                (YouTubeComment.risk_level == "low", 1),
                else_=0,
            ).desc(),
            YouTubeComment.published_at.desc(),
        )
        .limit(limit)
    ).all()
    return [
        {
            "comment_id": comment.comment_id,
            "text": comment.text,
            "video_id": video.video_id,
            "video_title": video.title,
            "comment_url": (
                "https://www.youtube.com/watch?"
                + urlencode({"v": video.video_id, "lc": comment.comment_id})
            ),
            "published_at": comment.published_at,
            "risk_level": comment.risk_level,
            "abuse_type": comment.abuse_type,
            "confidence": comment.confidence,
        }
        for comment, video in rows
    ]


def _author_comments(db: Session, author_channel_id: str, limit: int = 50) -> list[dict]:
    rows = db.execute(
        select(YouTubeComment, YouTubeVideo)
        .join(YouTubeVideo, YouTubeVideo.video_id == YouTubeComment.video_id)
        .where(YouTubeComment.author_channel_id == author_channel_id)
        .order_by(YouTubeComment.published_at.desc())
        .limit(limit)
    ).all()
    return [
        {
            "comment_id": comment.comment_id,
            "text": comment.text,
            "video_title": video.title,
            "comment_url": "https://www.youtube.com/watch?" + urlencode({"v": video.video_id, "lc": comment.comment_id}),
            "published_at": comment.published_at,
        }
        for comment, video in rows
    ]


def _activity_metrics(db: Session, video_id: str) -> dict:
    metrics = db.scalars(
        select(YouTubeVideoMetric)
        .where(YouTubeVideoMetric.video_id == video_id)
        .order_by(
            YouTubeVideoMetric.captured_at.desc(),
            YouTubeVideoMetric.id.desc(),
        )
        .limit(2)
    ).all()
    if len(metrics) < 2:
        return {
            "view_delta": None,
            "comment_delta": None,
            "activity_signal": "insufficient_data",
        }
    latest, previous = metrics
    view_delta = (
        latest.view_count - previous.view_count
        if latest.view_count is not None and previous.view_count is not None
        else None
    )
    comment_delta = (
        latest.public_comment_count - previous.public_comment_count
        if latest.public_comment_count is not None
        and previous.public_comment_count is not None
        else None
    )
    if (view_delta or 0) > 0 and (comment_delta or 0) > 0:
        signal = "rising"
    elif (view_delta or 0) > 0 or (comment_delta or 0) > 0:
        signal = "watch"
    else:
        signal = "normal"
    return {
        "view_delta": view_delta,
        "comment_delta": comment_delta,
        "activity_signal": signal,
    }


def _latest_historical_activity(db: Session) -> tuple[int, datetime | None]:
    run = db.scalar(
        select(YouTubeCollectionRun)
        .where(
            YouTubeCollectionRun.scope.in_(["historical", "historical_video", "historical_shorts"]),
            YouTubeCollectionRun.status == "completed",
        )
        .order_by(YouTubeCollectionRun.completed_at.desc(), YouTubeCollectionRun.id.desc())
    )
    if run is None or run.completed_at is None:
        return 0, None
    video_count = db.scalar(
        select(func.count(func.distinct(YouTubeComment.video_id))).where(
            YouTubeComment.collected_at >= run.started_at,
            YouTubeComment.collected_at <= run.completed_at,
        )
    ) or 0
    return video_count, as_kst(run.completed_at)


@router.get("/overview")
def get_youtube_overview(db: Session = Depends(get_db)):
    settings = get_settings()
    sync_operational_state(db)
    active = db.scalar(
        select(YouTubeVideo).where(YouTubeVideo.monitoring_status == "active")
    )
    active_payload = None
    if active is not None:
        comments = db.scalars(
            select(YouTubeComment)
            .where(YouTubeComment.video_id == active.video_id)
            .order_by(YouTubeComment.published_at.desc())
        ).all()
        now_seoul = datetime.now(ZoneInfo("Asia/Seoul"))
        today_start = datetime.combine(now_seoul.date(), time.min)
        today_comment_count = db.scalar(
            select(func.count(YouTubeComment.id)).where(
                YouTubeComment.video_id == active.video_id,
                YouTubeComment.published_at >= today_start,
                YouTubeComment.published_at <= now_seoul.replace(tzinfo=None),
            )
        ) or 0
        active_payload = {
            "video_id": active.video_id,
            "title": active.title,
            "url": f"https://www.youtube.com/watch?v={active.video_id}",
            "thumbnail_url": active.thumbnail_url,
            "published_at": active.published_at,
            "video_format": active.video_format,
            "format_label": _format_label(active.video_format),
            "format_reason": active.format_reason,
            "duration_seconds": active.duration_seconds,
            "last_collected_at": active.last_comment_collected_at,
            "comment_count": len(comments),
            "today_comment_count": today_comment_count,
            "sentiments": _distribution(comments, "sentiment"),
            "categories": _distribution(comments, "category"),
            "keywords": _keyword_summary(comments),
            "reaction_comments": _reaction_comment_evidence(comments),
            "recent_comments": [_comment_payload(comment) for comment in comments[:12]],
        }

    historical_payload = []
    historical_videos = db.scalars(
        select(YouTubeVideo)
        .where(YouTubeVideo.monitoring_status == "closed")
        .order_by(YouTubeVideo.published_at.desc())
    ).all()
    for video in historical_videos:
        comments = db.scalars(
            select(YouTubeComment)
            .where(YouTubeComment.video_id == video.video_id)
            .order_by(YouTubeComment.published_at.desc())
        ).all()
        if not comments:
            continue
        activity_metrics = _activity_metrics(db, video.video_id)
        historical_payload.append(
            {
                "video_id": video.video_id,
                "title": video.title,
                "url": f"https://www.youtube.com/watch?v={video.video_id}",
                "thumbnail_url": video.thumbnail_url,
                "published_at": video.published_at,
                "video_format": video.video_format,
                "format_label": _format_label(video.video_format),
                "format_reason": video.format_reason,
                "duration_seconds": video.duration_seconds,
                "view_count": video.view_count,
                "public_comment_count": video.public_comment_count,
                "new_comment_count": len(comments),
                "sentiments": _distribution(comments, "sentiment"),
                "keywords": _keyword_summary(comments, limit=6),
                "latest_comment_at": comments[0].published_at,
                **activity_metrics,
            }
        )

    active_formats = {}
    for video_format in ("video", "shorts"):
        format_video = db.scalar(
            select(YouTubeVideo)
            .where(
                YouTubeVideo.monitoring_status == "active",
                YouTubeVideo.video_format == video_format,
            )
            .order_by(YouTubeVideo.published_at.desc())
        )
        if format_video is not None:
            active_formats[video_format] = {
                "video_id": format_video.video_id,
                "title": format_video.title,
                "comment_count": db.scalar(
                    select(func.count(YouTubeComment.id)).where(
                        YouTubeComment.video_id == format_video.video_id
                    )
                ) or 0,
            }

    format_overviews = {}
    active_videos = db.scalars(
        select(YouTubeVideo)
        .where(YouTubeVideo.monitoring_status == "active")
        .order_by(YouTubeVideo.published_at.desc())
    ).all()
    for video_format in ("video", "shorts"):
        overview = _format_overview(
            db,
            video_format,
            [video for video in active_videos if video.video_format == video_format],
        )
        if overview:
            format_overviews[video_format] = overview

    top_commenters = db.scalars(
        select(YouTubeCommentAuthor)
        .where(YouTubeCommentAuthor.total_comment_count >= 2)
        .order_by(
            YouTubeCommentAuthor.total_comment_count.desc(),
            YouTubeCommentAuthor.last_seen_at.desc(),
        )
        .limit(5)
    ).all()
    flagged_authors = db.scalars(
        select(YouTubeCommentAuthor)
        .where(YouTubeCommentAuthor.review_status.in_(["watch", "review_required"]))
        .order_by(
            YouTubeCommentAuthor.suspected_abusive_count.desc(),
            YouTubeCommentAuthor.last_seen_at.desc(),
        )
        .limit(20)
    ).all()
    saved_authors = db.scalars(
        select(YouTubeCommentAuthor)
        .where(YouTubeCommentAuthor.review_status == "confirmed")
        .order_by(YouTubeCommentAuthor.reviewed_at.desc(), YouTubeCommentAuthor.last_seen_at.desc())
        .limit(50)
    ).all()
    latest_runs = db.scalars(
        select(YouTubeCollectionRun)
        .order_by(YouTubeCollectionRun.started_at.desc())
        .limit(8)
    ).all()

    historical_activity_video_count, historical_activity_at = _latest_historical_activity(db)
    return {
        "configured": _configured(settings),
        "collection_control": {
            "active": _collection_control(db, "active"),
            "historical": _collection_control(db, "historical"),
            "active_video": _collection_control(db, "active_video"),
            "active_shorts": _collection_control(db, "active_shorts"),
            "historical_video": _collection_control(db, "historical_video"),
            "historical_shorts": _collection_control(db, "historical_shorts"),
        },
        "channel_url": settings.youtube_channel_url,
        "active_video": active_payload,
        "active_formats": active_formats,
        "historical_videos": historical_payload,
        "historical_new_comment_video_count": historical_activity_video_count,
        "historical_new_comment_video_count_at": historical_activity_at,
        "format_overviews": format_overviews,
        "video_format_summary": {
            video_format: count
            for video_format, count in db.execute(
                select(YouTubeVideo.video_format, func.count(YouTubeVideo.video_id))
                .group_by(YouTubeVideo.video_format)
            ).all()
        },
        "top_commenters": [
            {
                "author_channel_id": author.author_channel_id,
                "display_name": author.latest_display_name,
                "channel_url": author.channel_url,
                "total_comment_count": author.total_comment_count,
                "last_seen_at": author.last_seen_at,
                "review_status": author.review_status,
                "comments": _author_comments(db, author.author_channel_id),
            }
            for author in top_commenters
        ],
        "saved_authors": [
            {
                "author_channel_id": author.author_channel_id,
                "display_name": author.latest_display_name,
                "channel_url": author.channel_url,
                "total_comment_count": author.total_comment_count,
                "suspected_abusive_count": author.suspected_abusive_count,
                "review_status": author.review_status,
                "reviewed_at": author.reviewed_at,
                "comments": _author_comments(db, author.author_channel_id),
            }
            for author in saved_authors
        ],
        "flagged_authors": [
            {
                "author_channel_id": author.author_channel_id,
                "display_name": author.latest_display_name,
                "channel_url": author.channel_url,
                "total_comment_count": author.total_comment_count,
                "suspected_abusive_count": author.suspected_abusive_count,
                "review_status": author.review_status,
                "review_task_id": db.scalar(select(ReviewTask.id).where(ReviewTask.target_type == "youtube_author", ReviewTask.target_id == author.author_channel_id)),
                "last_seen_at": author.last_seen_at,
                "evidence_comments": _author_evidence(db, author.author_channel_id),
            }
            for author in flagged_authors
        ],
        "runs": [
            {
                "run_id": run.id,
                "scope": run.scope,
                "status": run.status,
                "found_count": run.found_count,
                "saved_count": run.saved_count,
                "analyzed_count": run.analyzed_count,
                "error_message": run.error_message,
                "started_at": run.started_at,
                "completed_at": run.completed_at,
            }
            for run in latest_runs
        ],
    }


def _require_config(settings) -> None:
    if not _configured(settings):
        raise HTTPException(
            status_code=503,
            detail="YOUTUBE_API_KEY와 YOUTUBE_CHANNEL_URL 설정이 필요합니다.",
        )


@router.post("/run/active")
def run_active_youtube(
    db: Session = Depends(get_db),
    _: bool = Depends(require_admin),
):
    settings = get_settings()
    _require_config(settings)
    return enqueue("youtube", "YouTube 전체 최신 수집", lambda: youtube_all_task("active"))


@router.post("/run/active/{video_format}")
def run_active_youtube_by_format(
    video_format: str,
    db: Session = Depends(get_db),
    _: bool = Depends(require_admin),
):
    if video_format not in {"video", "shorts"}:
        raise HTTPException(400, detail="video_format은 video 또는 shorts여야 합니다.")
    settings = get_settings()
    _require_config(settings)
    label, task = task_for("active", video_format)
    return enqueue("youtube", label, task)


@router.post("/run/historical")
def run_historical_youtube(
    db: Session = Depends(get_db),
    _: bool = Depends(require_admin),
):
    settings = get_settings()
    _require_config(settings)
    return enqueue("youtube", "YouTube 전체 과거 수집", lambda: youtube_all_task("historical"))


@router.post("/run/historical/{video_format}")
def run_historical_youtube_by_format(
    video_format: str,
    db: Session = Depends(get_db),
    _: bool = Depends(require_admin),
):
    if video_format not in {"video", "shorts"}:
        raise HTTPException(400, detail="video_format은 video 또는 shorts여야 합니다.")
    settings = get_settings()
    _require_config(settings)
    label, task = task_for("historical", video_format)
    return enqueue("youtube", label, task)
