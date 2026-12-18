from dataclasses import replace
from datetime import datetime, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.database import Base
from app.models import (
    YouTubeComment,
    YouTubeCommentAuthor,
    YouTubeCollectionRun,
    YouTubeVideo,
    YouTubeVideoMetric,
)
from app.services.youtube_analysis import CommentAnalysis
from app.services.youtube_service import sync_active_video, sync_historical_comments
from app.services.youtube_sources import (
    YouTubeChannel,
    YouTubeCommentCandidate,
    YouTubeVideoCandidate,
)


def build_db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )
    return session_factory()


def _channel_resolver(url, api_key):
    return YouTubeChannel(
        channel_id="channel-1",
        title="A아티스트 A Artist",
        uploads_playlist_id="uploads-1",
    )


def _video(video_id, title, day):
    return YouTubeVideoCandidate(
        video_id=video_id,
        title=title,
        published_at=datetime(2026, 8, day, tzinfo=timezone.utc),
        thumbnail_url=f"https://img.example/{video_id}.jpg",
    )


def _comment(comment_id, video_id, text, hour):
    published_at = datetime(2026, 8, 3, hour, tzinfo=timezone.utc)
    return YouTubeCommentCandidate(
        comment_id=comment_id,
        video_id=video_id,
        author_channel_id="author-1",
        author_display_name="반복 작성자",
        author_channel_url="https://youtube.com/channel/author-1",
        text=text,
        like_count=0,
        published_at=published_at,
        updated_at=published_at,
    )


def test_sync_active_video_saves_comments_and_flags_repeated_abuse():
    db = build_db()

    def upload_lister(playlist_id, api_key, limit=5):
        return [_video("video-new", "최신 영상", 3)]

    def comment_lister(video_id, api_key):
        return [
            _comment("c1", video_id, "반복 모욕 댓글", 1),
            _comment("c2", video_id, "또 다른 괴롭힘 댓글", 2),
        ]

    def analyzer(items, *, base_url, model):
        return [
            CommentAnalysis(
                comment_id=comment_id,
                sentiment="negative",
                category="issue",
                risk_level="medium",
                abuse_type="harassment",
                confidence=0.9,
                keywords=["괴롭힘"],
            )
            for comment_id, _ in items
        ]

    run = sync_active_video(
        db,
        api_key="key",
        channel_url="https://youtube.com/@officialartist",
        ollama_base_url="http://ollama",
        ollama_model="qwen3:8b",
        channel_resolver=_channel_resolver,
        upload_lister=upload_lister,
        comment_lister=comment_lister,
        analyzer=analyzer,
    )

    video = db.scalar(select(YouTubeVideo))
    comments = db.scalars(select(YouTubeComment)).all()
    author = db.scalar(select(YouTubeCommentAuthor))

    assert run.status == "completed"
    assert run.found_count == 2
    assert run.saved_count == 2
    assert run.analyzed_count == 2
    assert video.video_id == "video-new"
    assert video.monitoring_status == "active"
    assert len(comments) == 2
    assert comments[0].analysis_status == "completed"
    assert author.author_channel_id == "author-1"
    assert author.total_comment_count == 2
    assert author.suspected_abusive_count == 2
    assert author.review_status == "review_required"


def test_new_upload_closes_previous_active_video():
    db = build_db()
    uploads = [[_video("video-old", "이전 영상", 2)], [_video("video-new", "새 영상", 3)]]

    def upload_lister(playlist_id, api_key, limit=5):
        return uploads.pop(0)

    def comment_lister(video_id, api_key):
        return []

    def analyzer(items, *, base_url, model):
        return []

    arguments = dict(
        db=db,
        api_key="key",
        channel_url="https://youtube.com/@officialartist",
        ollama_base_url="http://ollama",
        ollama_model="qwen3:8b",
        channel_resolver=_channel_resolver,
        upload_lister=upload_lister,
        comment_lister=comment_lister,
        analyzer=analyzer,
    )
    sync_active_video(**arguments)
    sync_active_video(**arguments)

    videos = {
        video.video_id: video
        for video in db.scalars(select(YouTubeVideo)).all()
    }
    assert videos["video-old"].monitoring_status == "closed"
    assert videos["video-old"].closed_at is not None
    assert videos["video-new"].monitoring_status == "active"


def test_active_video_formats_are_tracked_independently():
    db = build_db()
    existing = YouTubeVideo(
        video_id="video-active",
        channel_id="channel-1",
        channel_title="A아티스트 A Artist",
        title="현재 동영상",
        published_at=datetime(2026, 8, 2, tzinfo=timezone.utc),
        video_format="video",
        monitoring_status="active",
    )
    db.add(existing)
    db.commit()

    candidate = replace(_video("shorts-new", "최신 Shorts", 3), video_format="shorts")

    run = sync_active_video(
        db,
        api_key="key",
        channel_url="https://youtube.com/@officialartist",
        ollama_base_url="http://ollama",
        ollama_model="qwen3:8b",
        channel_resolver=_channel_resolver,
        upload_lister=lambda *args, **kwargs: [candidate],
        comment_lister=lambda *args, **kwargs: [],
        analyzer=lambda *args, **kwargs: [],
        video_format="shorts",
    )

    videos = {video.video_id: video for video in db.scalars(select(YouTubeVideo)).all()}
    assert run.scope == "active_shorts"
    assert videos["video-active"].monitoring_status == "active"
    assert videos["shorts-new"].monitoring_status == "active"


def test_sync_deduplicates_existing_comment_id():
    db = build_db()

    def upload_lister(playlist_id, api_key, limit=5):
        return [_video("video-new", "최신 영상", 3)]

    def comment_lister(video_id, api_key):
        return [_comment("same-comment", video_id, "목소리가 좋아요", 1)]

    def analyzer(items, *, base_url, model):
        return [
            CommentAnalysis(
                comment_id="same-comment",
                sentiment="positive",
                category="vocal",
                risk_level="none",
                abuse_type="none",
                confidence=0.9,
                keywords=["목소리"],
            )
        ] if items else []

    arguments = dict(
        db=db,
        api_key="key",
        channel_url="https://youtube.com/@officialartist",
        ollama_base_url="http://ollama",
        ollama_model="qwen3:8b",
        channel_resolver=_channel_resolver,
        upload_lister=upload_lister,
        comment_lister=comment_lister,
        analyzer=analyzer,
    )
    first = sync_active_video(**arguments)
    second = sync_active_video(**arguments)

    assert first.saved_count == 1
    assert second.saved_count == 0
    assert len(db.scalars(select(YouTubeComment)).all()) == 1
    assert len(db.scalars(select(YouTubeCollectionRun)).all()) == 2


def test_active_sync_limits_analysis_batch_size():
    db = build_db()
    batch_sizes = []

    def upload_lister(playlist_id, api_key, limit=5):
        return [_video("video-new", "최신 영상", 3)]

    def comment_lister(video_id, api_key):
        return [
            YouTubeCommentCandidate(
                comment_id=f"comment-{index}",
                video_id=video_id,
                author_channel_id=f"author-{index}",
                author_display_name=f"작성자 {index}",
                author_channel_url=None,
                text=f"댓글 {index}",
                like_count=0,
                published_at=datetime(2026, 8, 3, 1, tzinfo=timezone.utc),
                updated_at=datetime(2026, 8, 3, 1, tzinfo=timezone.utc),
            )
            for index in range(25)
        ]

    def analyzer(items, *, base_url, model):
        batch_sizes.append(len(items))
        return [
            CommentAnalysis(
                comment_id=comment_id,
                sentiment="neutral",
                category="other",
                risk_level="none",
                abuse_type="none",
                confidence=0.7,
                keywords=[],
            )
            for comment_id, _ in items
        ]

    sync_active_video(
        db,
        api_key="key",
        channel_url="https://youtube.com/@officialartist",
        ollama_base_url="http://ollama",
        ollama_model="qwen3:4b",
        analysis_batch_size=10,
        channel_resolver=_channel_resolver,
        upload_lister=upload_lister,
        comment_lister=comment_lister,
        analyzer=analyzer,
    )

    assert batch_sizes == [10, 10, 5]


def test_historical_sync_excludes_active_video_and_saves_old_video_comment():
    db = build_db()
    db.add(
        YouTubeVideo(
            video_id="active-video",
            channel_id="channel-1",
            channel_title="A아티스트 A Artist",
            title="현재 영상",
            published_at=datetime(2026, 8, 3, tzinfo=timezone.utc),
            monitoring_status="active",
        )
    )
    db.commit()

    def channel_comment_lister(channel_id, api_key):
        return [
            _comment("active-comment", "active-video", "현재 영상 댓글", 1),
            _comment("old-comment", "old-video", "과거 영상에 새 댓글", 2),
        ]

    def detail_lister(video_ids, api_key):
        assert video_ids == ["old-video"]
        return [
            YouTubeVideoCandidate(
                video_id="old-video",
                title="과거 인기 영상",
                published_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                thumbnail_url="https://img.example/old.jpg",
                view_count=12000,
                comment_count=340,
            )
        ]

    def analyzer(items, *, base_url, model):
        return [
            CommentAnalysis(
                comment_id=comment_id,
                sentiment="positive",
                category="support",
                risk_level="none",
                abuse_type="none",
                confidence=0.8,
                keywords=["과거영상"],
            )
            for comment_id, _ in items
        ]

    run = sync_historical_comments(
        db,
        api_key="key",
        channel_id="channel-1",
        channel_title="A아티스트 A Artist",
        ollama_base_url="http://ollama",
        ollama_model="qwen3:8b",
        comment_lister=channel_comment_lister,
        detail_lister=detail_lister,
        analyzer=analyzer,
    )

    comments = db.scalars(select(YouTubeComment)).all()
    old_video = db.get(YouTubeVideo, "old-video")
    assert run.scope == "historical"
    assert run.found_count == 2
    assert run.saved_count == 1
    assert [comment.comment_id for comment in comments] == ["old-comment"]
    assert old_video.monitoring_status == "closed"
    assert old_video.view_count == 12000
    assert old_video.public_comment_count == 340


def test_historical_sync_keeps_public_metric_snapshots():
    db = build_db()
    db.add(
        YouTubeVideo(
            video_id="active-video",
            channel_id="channel-1",
            channel_title="A아티스트 A Artist",
            title="현재 영상",
            published_at=datetime(2026, 8, 3, tzinfo=timezone.utc),
            monitoring_status="active",
        )
    )
    db.commit()
    view_counts = [12000, 12500]

    def channel_comment_lister(channel_id, api_key):
        return [_comment("old-comment", "old-video", "다시 듣고 있어요", 2)]

    def detail_lister(video_ids, api_key):
        return [
            YouTubeVideoCandidate(
                video_id="old-video",
                title="과거 영상",
                published_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                thumbnail_url=None,
                view_count=view_counts.pop(0),
                comment_count=340,
            )
        ]

    def analyzer(items, *, base_url, model):
        return [
            CommentAnalysis(
                comment_id=comment_id,
                sentiment="positive",
                category="support",
                risk_level="none",
                abuse_type="none",
                confidence=0.8,
                keywords=["다시듣기"],
            )
            for comment_id, _ in items
        ]

    arguments = dict(
        db=db,
        api_key="key",
        channel_id="channel-1",
        channel_title="A아티스트 A Artist",
        ollama_base_url="http://ollama",
        ollama_model="qwen3:8b",
        comment_lister=channel_comment_lister,
        detail_lister=detail_lister,
        analyzer=analyzer,
    )
    sync_historical_comments(**arguments)
    sync_historical_comments(**arguments)

    metrics = db.scalars(
        select(YouTubeVideoMetric).order_by(YouTubeVideoMetric.id)
    ).all()
    assert [metric.view_count for metric in metrics] == [12000, 12500]
    assert metrics[-1].view_count - metrics[-2].view_count == 500


def test_sync_active_video_skips_without_failing_when_no_video_of_that_format():
    """채널이 Shorts만 올린 기간에는 일반 영상이 없다. 장애가 아니라 데이터 부재다.

    2026-10-21에 최근 업로드 다섯 건이 전부 Shorts여서 YouTube 작업이 실패했다.
    """
    db = build_db()
    shorts = YouTubeVideoCandidate(
        video_id="short-1",
        title="숏폼",
        published_at=datetime(2026, 10, 20, tzinfo=timezone.utc),
        thumbnail_url="https://img.example/short-1.jpg",
        duration_seconds=39,
        video_format="shorts",
    )

    def upload_lister(playlist_id, api_key, limit=5):
        return [shorts]

    def detail_lister(video_ids, api_key):
        return [shorts]

    def comment_lister(video_id, api_key):  # 불려서는 안 된다
        raise AssertionError("댓글을 수집하지 않아야 한다")

    run = sync_active_video(
        db,
        api_key="key",
        channel_url="https://youtube.com/@officialartist",
        ollama_base_url="http://ollama",
        ollama_model="qwen3:8b",
        channel_resolver=_channel_resolver,
        upload_lister=upload_lister,
        comment_lister=comment_lister,
        detail_lister=detail_lister,
        video_format="video",
    )

    assert run.status == "completed"
    assert run.found_count == 0
    assert "video 영상이 없어" in run.error_message


def test_spam_is_not_counted_as_abuse_against_the_artist():
    """스팸은 사람이 볼 이유는 있어도 아티스트를 향한 공격이 아니다(ADR-0035)."""
    db = build_db()

    def upload_lister(playlist_id, api_key, limit=5):
        return [_video("video-new", "최신 영상", 3)]

    def comment_lister(video_id, api_key):
        return [
            _comment("c1", video_id, "☃︎🎅🎄❄☃🎁🦌", 1),
            _comment("c2", video_id, "Pertamax", 2),
        ]

    def analyzer(items, *, base_url, model):
        return [
            CommentAnalysis(
                comment_id=comment_id,
                sentiment="neutral",
                category="spam",
                risk_level="low",
                abuse_type="spam",
                confidence=0.9,
                keywords=[],
            )
            for comment_id, _ in items
        ]

    sync_active_video(
        db,
        api_key="key",
        channel_url="https://youtube.com/@officialartist",
        ollama_base_url="http://ollama",
        ollama_model="qwen3:8b",
        channel_resolver=_channel_resolver,
        upload_lister=upload_lister,
        comment_lister=comment_lister,
        analyzer=analyzer,
    )

    author = db.scalar(select(YouTubeCommentAuthor))
    assert author.suspected_abusive_count == 0
    assert author.review_status == "normal"
