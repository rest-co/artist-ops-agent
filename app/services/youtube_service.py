import json
import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    YouTubeComment,
    YouTubeCommentAuthor,
    YouTubeCollectionRun,
    YouTubeVideo,
    YouTubeVideoMetric,
)
from app.services.youtube_analysis import ATTACK_ABUSE_TYPES, analyze_comment_batch
from app.services.youtube_sources import (
    list_channel_comments,
    list_latest_uploads,
    list_video_details,
    list_video_comments,
    resolve_channel,
)
from app.timezone import now_kst


logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return now_kst()


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _activate_latest_video(db: Session, channel, candidate, video_format: str | None = None) -> YouTubeVideo:
    active_videos = db.scalars(
        select(YouTubeVideo).where(
            YouTubeVideo.monitoring_status == "active",
            *([YouTubeVideo.video_format == video_format] if video_format else []),
        )
    ).all()
    now = _utcnow()
    for active in active_videos:
        if active.video_id != candidate.video_id:
            active.monitoring_status = "closed"
            active.closed_at = now

    video = db.get(YouTubeVideo, candidate.video_id)
    if video is None:
        video = YouTubeVideo(
            video_id=candidate.video_id,
            channel_id=channel.channel_id,
            channel_title=channel.title,
            title=candidate.title,
            thumbnail_url=candidate.thumbnail_url,
            published_at=candidate.published_at,
            duration_seconds=candidate.duration_seconds,
            video_format=candidate.video_format,
            format_reason=candidate.format_reason,
            monitoring_status="active",
            activated_at=now,
        )
        db.add(video)
    else:
        video.channel_title = channel.title
        video.title = candidate.title
        video.thumbnail_url = candidate.thumbnail_url
        video.published_at = candidate.published_at
        video.duration_seconds = candidate.duration_seconds
        video.video_format = candidate.video_format
        video.format_reason = candidate.format_reason
        video.monitoring_status = "active"
        video.closed_at = None
        if video.activated_at is None:
            video.activated_at = now
    db.flush()
    return video


def _upsert_author(
    db: Session,
    candidate,
    authors_by_id: dict[str, YouTubeCommentAuthor],
) -> YouTubeCommentAuthor | None:
    if not candidate.author_channel_id:
        return None
    author = authors_by_id.get(candidate.author_channel_id)
    if author is None:
        author = db.get(YouTubeCommentAuthor, candidate.author_channel_id)
    if author is None:
        author = YouTubeCommentAuthor(
            author_channel_id=candidate.author_channel_id,
            latest_display_name=candidate.author_display_name,
            channel_url=candidate.author_channel_url,
            first_seen_at=candidate.published_at,
            last_seen_at=candidate.published_at,
            total_comment_count=0,
            suspected_abusive_count=0,
            review_status="normal",
        )
        db.add(author)
    authors_by_id[candidate.author_channel_id] = author
    author.latest_display_name = candidate.author_display_name
    author.channel_url = candidate.author_channel_url
    if _as_utc(candidate.published_at) > _as_utc(author.last_seen_at):
        author.last_seen_at = candidate.published_at
    author.total_comment_count += 1
    return author


def _apply_analyses(db: Session, comments_by_id: dict, analyses) -> None:
    high_risk_authors = set()
    for analysis in analyses:
        comment = comments_by_id[analysis.comment_id]
        comment.sentiment = analysis.sentiment
        comment.category = analysis.category
        comment.risk_level = analysis.risk_level
        comment.abuse_type = analysis.abuse_type
        comment.confidence = analysis.confidence
        comment.keywords_json = json.dumps(analysis.keywords, ensure_ascii=False)
        comment.analysis_status = "completed"
        if comment.author_channel_id and analysis.abuse_type in ATTACK_ABUSE_TYPES:
            author = db.get(YouTubeCommentAuthor, comment.author_channel_id)
            author.suspected_abusive_count += 1
            if analysis.risk_level == "high":
                high_risk_authors.add(author.author_channel_id)

    affected_author_ids = {
        comment.author_channel_id
        for comment in comments_by_id.values()
        if comment.author_channel_id
    }
    for author_id in affected_author_ids:
        author = db.get(YouTubeCommentAuthor, author_id)
        if author_id in high_risk_authors or author.suspected_abusive_count >= 2:
            author.review_status = "review_required"
        elif author.suspected_abusive_count == 1:
            author.review_status = "watch"


def sync_active_video(
    db: Session,
    *,
    api_key: str,
    channel_url: str,
    ollama_base_url: str,
    ollama_model: str,
    analysis_batch_size: int = 10,
    channel_resolver=resolve_channel,
    upload_lister=list_latest_uploads,
    comment_lister=list_video_comments,
    analyzer=analyze_comment_batch,
    detail_lister=None,
    video_format: str | None = None,
) -> YouTubeCollectionRun:
    run = YouTubeCollectionRun(scope=f"active_{video_format}" if video_format else "active", status="running")
    db.add(run)
    db.commit()
    db.refresh(run)

    try:
        channel = channel_resolver(channel_url, api_key)
        uploads = upload_lister(channel.uploads_playlist_id, api_key, limit=20)
        if not uploads:
            raise RuntimeError("YouTube 채널에서 공개 업로드 영상을 찾지 못했습니다.")
        latest_upload = uploads[0]
        if detail_lister is not None:
            details = detail_lister([upload.video_id for upload in uploads], api_key)
            if video_format:
                details = [detail for detail in details if detail.video_format == video_format]
            if details:
                details_by_id = {detail.video_id: detail for detail in details}
                latest_upload = next(
                    (details_by_id[upload.video_id] for upload in uploads if upload.video_id in details_by_id),
                    details[0],
                )
        if video_format and latest_upload.video_format != video_format:
            # 채널이 요즘 Shorts만 올리면 최근 업로드에 일반 영상이 없다. 이건
            # 장애가 아니라 데이터 부재다(ADR-0005). 기사 0건인 날을 실패로 보지
            # 않는 것과 같게 처리한다. 2026-10-21에 다섯 건이 전부 Shorts였다.
            logger.info("최근 %s 영상이 없어 건너뜁니다 (최근 업로드 %s건)", video_format, len(uploads))
            run.status = "completed"
            run.error_message = f"최근 업로드에 {video_format} 영상이 없어 건너뜀"
            run.completed_at = _utcnow()
            db.commit()
            db.refresh(run)
            return run
        video = _activate_latest_video(db, channel, latest_upload, video_format)
        run.channel_id = channel.channel_id
        run.video_id = video.video_id

        candidates = comment_lister(video.video_id, api_key)
        run.found_count = len(candidates)
        new_comments = {}
        authors_by_id = {}
        for candidate in candidates:
            exists = db.scalar(
                select(YouTubeComment.id).where(
                    YouTubeComment.comment_id == candidate.comment_id
                )
            )
            if exists is not None:
                continue
            _upsert_author(db, candidate, authors_by_id)
            comment = YouTubeComment(
                comment_id=candidate.comment_id,
                video_id=video.video_id,
                author_channel_id=candidate.author_channel_id,
                author_display_name=candidate.author_display_name,
                author_channel_url=candidate.author_channel_url,
                text=candidate.text,
                like_count=candidate.like_count,
                published_at=candidate.published_at,
                updated_at=candidate.updated_at,
                analysis_status="pending",
            )
            db.add(comment)
            new_comments[candidate.comment_id] = comment
        db.flush()
        run.saved_count = len(new_comments)

        items = [
            (comment_id, comment.text)
            for comment_id, comment in new_comments.items()
        ]
        analyses = []
        for start in range(0, len(items), analysis_batch_size):
            analyses.extend(
                analyzer(
                    items[start : start + analysis_batch_size],
                    base_url=ollama_base_url,
                    model=ollama_model,
                )
            )
        _apply_analyses(db, new_comments, analyses)
        run.analyzed_count = len(analyses)
        video.last_comment_collected_at = _utcnow()
        run.status = "completed"
        run.completed_at = _utcnow()
        db.commit()
        db.refresh(run)
        return run
    except Exception as exc:
        db.rollback()
        failed_run = db.get(YouTubeCollectionRun, run.id)
        failed_run.status = "failed"
        failed_run.error_message = str(exc)[:4000]
        failed_run.completed_at = _utcnow()
        db.commit()
        raise


def sync_historical_comments(
    db: Session,
    *,
    api_key: str,
    channel_id: str,
    channel_title: str,
    ollama_base_url: str,
    ollama_model: str,
    analysis_batch_size: int = 10,
    comment_lister=list_channel_comments,
    detail_lister=list_video_details,
    analyzer=analyze_comment_batch,
    video_format: str | None = None,
) -> YouTubeCollectionRun:
    run = YouTubeCollectionRun(
        scope=f"historical_{video_format}" if video_format else "historical",
        status="running", channel_id=channel_id
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    try:
        active_video_ids = set(
            db.scalars(
                select(YouTubeVideo.video_id).where(YouTubeVideo.monitoring_status == "active")
            ).all()
        )
        candidates = comment_lister(channel_id, api_key)
        run.found_count = len(candidates)
        historical_candidates = [
            candidate
            for candidate in candidates
            if candidate.video_id not in active_video_ids
        ]
        video_ids = list(
            dict.fromkeys(candidate.video_id for candidate in historical_candidates)
        )
        details = detail_lister(video_ids, api_key)
        details_by_id = {detail.video_id: detail for detail in details}
        if video_format:
            historical_candidates = [
                candidate for candidate in historical_candidates
                if details_by_id.get(candidate.video_id)
                and details_by_id[candidate.video_id].video_format == video_format
            ]
            video_ids = list(dict.fromkeys(candidate.video_id for candidate in historical_candidates))
        for video_id in video_ids:
            detail = details_by_id.get(video_id)
            if detail is None:
                continue
            video = db.get(YouTubeVideo, video_id)
            if video is None:
                video = YouTubeVideo(
                    video_id=video_id,
                    channel_id=channel_id,
                    channel_title=channel_title,
                    title=detail.title,
                    thumbnail_url=detail.thumbnail_url,
                    published_at=detail.published_at,
                    duration_seconds=detail.duration_seconds,
                    video_format=detail.video_format,
                    format_reason=detail.format_reason,
                    monitoring_status="closed",
                )
                db.add(video)
            video.title = detail.title
            video.thumbnail_url = detail.thumbnail_url
            video.view_count = detail.view_count
            video.public_comment_count = detail.comment_count
            video.duration_seconds = detail.duration_seconds
            video.video_format = detail.video_format
            video.format_reason = detail.format_reason
            db.add(
                YouTubeVideoMetric(
                    video_id=video_id,
                    view_count=detail.view_count,
                    public_comment_count=detail.comment_count,
                )
            )
        db.flush()

        new_comments = {}
        authors_by_id = {}
        for candidate in historical_candidates:
            if candidate.video_id not in details_by_id:
                continue
            exists = db.scalar(
                select(YouTubeComment.id).where(
                    YouTubeComment.comment_id == candidate.comment_id
                )
            )
            if exists is not None:
                continue
            _upsert_author(db, candidate, authors_by_id)
            comment = YouTubeComment(
                comment_id=candidate.comment_id,
                video_id=candidate.video_id,
                author_channel_id=candidate.author_channel_id,
                author_display_name=candidate.author_display_name,
                author_channel_url=candidate.author_channel_url,
                text=candidate.text,
                like_count=candidate.like_count,
                published_at=candidate.published_at,
                updated_at=candidate.updated_at,
                analysis_status="pending",
            )
            db.add(comment)
            new_comments[candidate.comment_id] = comment
        db.flush()
        run.saved_count = len(new_comments)

        items = [
            (comment_id, comment.text)
            for comment_id, comment in new_comments.items()
        ]
        analyses = []
        for start in range(0, len(items), analysis_batch_size):
            analyses.extend(
                analyzer(
                    items[start : start + analysis_batch_size],
                    base_url=ollama_base_url,
                    model=ollama_model,
                )
            )
        _apply_analyses(db, new_comments, analyses)
        run.analyzed_count = len(analyses)
        run.status = "completed"
        run.completed_at = _utcnow()
        db.commit()
        db.refresh(run)
        return run
    except Exception as exc:
        db.rollback()
        failed_run = db.get(YouTubeCollectionRun, run.id)
        failed_run.status = "failed"
        failed_run.error_message = str(exc)[:4000]
        failed_run.completed_at = _utcnow()
        db.commit()
        raise

