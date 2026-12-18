import json
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import (
    YouTubeComment,
    YouTubeCommentAuthor,
    YouTubeVideo,
    YouTubeVideoMetric,
)
from app.routers.youtube import _reaction_comment_evidence
from app.services.admin_auth import require_admin


def build_youtube_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    def override_db():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[require_admin] = lambda: True
    return TestClient(app), engine


def test_reaction_comment_evidence_limits_each_classification_to_ten():
    comments = [
        SimpleNamespace(
            comment_id=f"positive-{index}",
            author_display_name="시청자",
            author_channel_id=None,
            text="좋아요",
            like_count=0,
            published_at=None,
            sentiment="positive",
            category="support",
            risk_level="none",
            abuse_type="none",
            confidence=0.9,
        )
        for index in range(11)
    ]

    evidence = _reaction_comment_evidence(comments)

    assert len(evidence["sentiment"]["positive"]) == 10
    assert len(evidence["category"]["support"]) == 10


def test_youtube_overview_separates_active_and_historical_reactions(monkeypatch):
    import app.routers.youtube as youtube_router

    monkeypatch.setattr(
        youtube_router,
        "get_settings",
        lambda: type(
            "Settings",
            (),
            {
                "youtube_api_key": "configured",
                "youtube_channel_url": "https://youtube.com/@officialartist",
            },
        )(),
    )
    client, engine = build_youtube_client()
    with Session(engine) as db:
        db.add_all(
            [
                YouTubeVideo(
                    video_id="active-video",
                    channel_id="channel-1",
                    channel_title="A아티스트 A Artist",
                    title="현재 영상",
                    published_at=datetime(2026, 8, 3, tzinfo=timezone.utc),
                    monitoring_status="active",
                    thumbnail_url="https://img.example/active.jpg",
                ),
                YouTubeVideo(
                    video_id="old-video",
                    channel_id="channel-1",
                    channel_title="A아티스트 A Artist",
                    title="과거 영상",
                    published_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                    monitoring_status="closed",
                    view_count=12000,
                ),
                YouTubeCommentAuthor(
                    author_channel_id="author-risk",
                    latest_display_name="검토 계정",
                    total_comment_count=3,
                    suspected_abusive_count=2,
                    review_status="review_required",
                ),
            ]
        )
        db.flush()
        db.add_all(
            [
                YouTubeVideoMetric(
                    video_id="old-video",
                    view_count=12000,
                    public_comment_count=340,
                    captured_at=datetime(2026, 8, 3, 1, tzinfo=timezone.utc),
                ),
                YouTubeVideoMetric(
                    video_id="old-video",
                    view_count=12500,
                    public_comment_count=344,
                    captured_at=datetime(2026, 8, 3, 2, tzinfo=timezone.utc),
                ),
                YouTubeComment(
                    comment_id="c1",
                    video_id="active-video",
                    author_channel_id=None,
                    author_display_name="시청자1",
                    text="목소리와 가사가 좋아요",
                    published_at=datetime(2026, 8, 3, 1, tzinfo=timezone.utc),
                    updated_at=datetime(2026, 8, 3, 1, tzinfo=timezone.utc),
                    sentiment="positive",
                    category="vocal",
                    risk_level="none",
                    abuse_type="none",
                    confidence=0.9,
                    keywords_json=json.dumps(["목소리", "가사"], ensure_ascii=False),
                    analysis_status="completed",
                ),
                YouTubeComment(
                    comment_id="c2",
                    video_id="old-video",
                    author_channel_id="author-risk",
                    author_display_name="검토 계정",
                    text="과거 영상의 새 댓글",
                    published_at=datetime(2026, 8, 3, 2, tzinfo=timezone.utc),
                    updated_at=datetime(2026, 8, 3, 2, tzinfo=timezone.utc),
                    sentiment="negative",
                    category="issue",
                    risk_level="medium",
                    abuse_type="harassment",
                    confidence=0.85,
                    keywords_json=json.dumps(["과거영상"], ensure_ascii=False),
                    analysis_status="completed",
                ),
            ]
        )
        db.commit()

    with client:
        response = client.get("/youtube/overview")
    app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload["configured"] is True
    assert payload["active_video"]["video_id"] == "active-video"
    assert payload["active_video"]["comment_count"] == 1
    assert payload["active_video"]["today_comment_count"] == 0
    assert payload["active_video"]["sentiments"]["positive"] == 1
    reactions = payload["active_video"]["reaction_comments"]
    assert [item["comment_id"] for item in reactions["sentiment"]["positive"]] == ["c1"]
    assert reactions["sentiment"].get("negative", []) == []
    assert [item["comment_id"] for item in reactions["category"]["vocal"]] == ["c1"]
    assert payload["active_video"]["keywords"][0]["keyword"] == "목소리"
    assert payload["historical_videos"][0]["video_id"] == "old-video"
    assert payload["historical_videos"][0]["new_comment_count"] == 1
    assert payload["historical_videos"][0]["view_delta"] == 500
    assert payload["historical_videos"][0]["comment_delta"] == 4
    assert payload["historical_videos"][0]["activity_signal"] == "rising"
    assert payload["flagged_authors"][0]["author_channel_id"] == "author-risk"
    evidence = payload["flagged_authors"][0]["evidence_comments"]
    assert len(evidence) == 1
    assert evidence[0]["comment_id"] == "c2"
    assert evidence[0]["text"] == "과거 영상의 새 댓글"
    assert evidence[0]["video_title"] == "과거 영상"
    assert evidence[0]["comment_url"] == (
        "https://www.youtube.com/watch?v=old-video&lc=c2"
    )
    assert evidence[0]["risk_level"] == "medium"
    assert evidence[0]["abuse_type"] == "harassment"
    assert evidence[0]["confidence"] == 0.85


def test_run_active_youtube_endpoint_returns_run_counts(monkeypatch):
    import app.routers.youtube as youtube_router

    client, _ = build_youtube_client()
    monkeypatch.setattr(
        youtube_router,
        "get_settings",
        lambda: type(
            "Settings",
            (),
            {
                "youtube_api_key": "key",
                "youtube_channel_url": "https://youtube.com/@officialartist",
            },
        )(),
    )

    with client:
        response = client.post("/youtube/run/active")
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["status"] == "queued"
    assert response.json()["kind"] == "youtube"
