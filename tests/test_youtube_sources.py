from datetime import datetime, timezone

from app.services.youtube_sources import (
    classify_video_format,
    extract_channel_handle,
    list_channel_comments,
    list_latest_uploads,
    list_video_details,
    list_video_comments,
    parse_duration_seconds,
    resolve_channel,
)


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


def test_extract_channel_handle_from_public_url():
    assert (
        extract_channel_handle("https://www.youtube.com/@officialartist")
        == "@officialartist"
    )


def test_resolve_channel_returns_upload_playlist():
    calls = []

    def fake_get(url, *, params, timeout):
        calls.append((url, params, timeout))
        return FakeResponse(
            {
                "items": [
                    {
                        "id": "channel-1",
                        "snippet": {"title": "A아티스트 A Artist"},
                        "contentDetails": {
                            "relatedPlaylists": {"uploads": "uploads-1"}
                        },
                    }
                ]
            }
        )

    channel = resolve_channel(
        "https://www.youtube.com/@officialartist",
        "api-key",
        http_get=fake_get,
    )

    assert channel.channel_id == "channel-1"
    assert channel.title == "A아티스트 A Artist"
    assert channel.uploads_playlist_id == "uploads-1"
    assert calls[0][1]["forHandle"] == "@officialartist"
    assert calls[0][1]["key"] == "api-key"


def test_list_latest_uploads_parses_video_metadata():
    def fake_get(url, *, params, timeout):
        return FakeResponse(
            {
                "items": [
                    {
                        "contentDetails": {"videoId": "video-1"},
                        "snippet": {
                            "title": "새 영상",
                            "publishedAt": "2026-08-03T01:02:03Z",
                            "thumbnails": {
                                "medium": {"url": "https://img.example/video-1.jpg"}
                            },
                        },
                    }
                ]
            }
        )

    videos = list_latest_uploads(
        "uploads-1", "api-key", limit=3, http_get=fake_get
    )

    assert len(videos) == 1
    assert videos[0].video_id == "video-1"
    assert videos[0].title == "새 영상"
    assert videos[0].published_at == datetime(
        2026, 8, 3, 1, 2, 3, tzinfo=timezone.utc
    )
    assert videos[0].thumbnail_url == "https://img.example/video-1.jpg"


def _comment_thread_payload(video_id="video-1"):
    return {
        "items": [
            {
                "snippet": {
                    "videoId": video_id,
                    "topLevelComment": {
                        "id": "comment-1",
                        "snippet": {
                            "authorDisplayName": "시청자",
                            "authorChannelId": {"value": "author-1"},
                            "authorChannelUrl": "https://youtube.com/channel/author-1",
                            "textOriginal": "목소리와 가사가 정말 좋아요",
                            "likeCount": 7,
                            "publishedAt": "2026-08-03T02:00:00Z",
                            "updatedAt": "2026-08-03T02:00:00Z",
                        },
                    },
                }
            }
        ]
    }


def test_list_video_comments_parses_public_author_identity():
    def fake_get(url, *, params, timeout):
        assert params["videoId"] == "video-1"
        assert params["order"] == "time"
        assert params["textFormat"] == "plainText"
        return FakeResponse(_comment_thread_payload())

    comments = list_video_comments("video-1", "api-key", http_get=fake_get)

    assert len(comments) == 1
    assert comments[0].comment_id == "comment-1"
    assert comments[0].video_id == "video-1"
    assert comments[0].author_channel_id == "author-1"
    assert comments[0].author_display_name == "시청자"
    assert comments[0].text == "목소리와 가사가 정말 좋아요"
    assert comments[0].like_count == 7


def test_list_channel_comments_uses_channel_wide_filter():
    def fake_get(url, *, params, timeout):
        assert params["allThreadsRelatedToChannelId"] == "channel-1"
        assert "videoId" not in params
        return FakeResponse(_comment_thread_payload(video_id="old-video"))

    comments = list_channel_comments("channel-1", "api-key", http_get=fake_get)

    assert comments[0].video_id == "old-video"


def test_list_video_details_returns_public_statistics():
    def fake_get(url, *, params, timeout):
        assert params["id"] == "video-1,video-2"
        return FakeResponse(
            {
                "items": [
                    {
                        "id": "video-1",
                        "snippet": {
                            "title": "과거 영상",
                            "publishedAt": "2025-01-02T03:04:05Z",
                            "thumbnails": {
                                "default": {"url": "https://img.example/old.jpg"}
                            },
                        },
                        "contentDetails": {"duration": "PT4M"},
                        "statistics": {
                            "viewCount": "12000",
                            "commentCount": "340",
                        },
                    }
                ]
            }
        )

    def fake_head(url, *, follow_redirects, timeout):
        assert url == "https://www.youtube.com/shorts/video-1"
        assert follow_redirects is False
        return type("Response", (), {"status_code": 303})()

    videos = list_video_details(
        ["video-1", "video-2"], "api-key", http_get=fake_get, http_head=fake_head
    )

    assert videos[0].video_id == "video-1"
    assert videos[0].view_count == 12000
    assert videos[0].comment_count == 340


def test_duration_and_format_classification_use_explicit_heuristic():
    assert parse_duration_seconds("PT45S") == 45
    assert parse_duration_seconds("PT2M30S") == 150
    assert parse_duration_seconds("PT4M") == 240
    class HeadResponse:
        status_code = 200

    assert classify_video_format("shorts-1", http_head=lambda *args, **kwargs: HeadResponse()) == ("shorts", "shorts_url_200")

    class RedirectResponse:
        status_code = 303

    assert classify_video_format("video-1", http_head=lambda *args, **kwargs: RedirectResponse()) == ("video", "shorts_url_redirect")
