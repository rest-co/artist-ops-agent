from dataclasses import dataclass
from datetime import datetime
import re
from urllib.parse import urlparse

import httpx


YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"


@dataclass(frozen=True)
class YouTubeChannel:
    channel_id: str
    title: str
    uploads_playlist_id: str


@dataclass(frozen=True)
class YouTubeVideoCandidate:
    video_id: str
    title: str
    published_at: datetime
    thumbnail_url: str | None
    view_count: int | None = None
    comment_count: int | None = None
    duration_seconds: int | None = None
    video_format: str = "unknown"
    format_reason: str = "unclassified"


@dataclass(frozen=True)
class YouTubeCommentCandidate:
    comment_id: str
    video_id: str
    author_channel_id: str | None
    author_display_name: str
    author_channel_url: str | None
    text: str
    like_count: int
    published_at: datetime
    updated_at: datetime


def parse_duration_seconds(value: str) -> int:
    match = re.fullmatch(r"P(?:\d+D)?T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value or "")
    if not match:
        raise ValueError(f"지원하지 않는 YouTube duration 형식입니다: {value}")
    hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def classify_video_format(
    video_id: str,
    *,
    http_head=httpx.head,
    timeout: int = 10,
) -> tuple[str, str]:
    try:
        response = http_head(
            f"https://www.youtube.com/shorts/{video_id}",
            follow_redirects=False,
            timeout=timeout,
        )
    except httpx.HTTPError:
        return "unknown", "shorts_url_check_failed"
    if response.status_code == 200:
        return "shorts", "shorts_url_200"
    if 300 <= response.status_code < 400:
        return "video", "shorts_url_redirect"
    return "unknown", f"shorts_url_status_{response.status_code}"


def extract_channel_handle(channel_url: str) -> str:
    path = urlparse(channel_url.strip()).path.strip("/")
    if not path:
        raise ValueError("YouTube 채널 URL에 채널 식별자가 없습니다.")
    return path.split("/")[-1]


def resolve_channel(
    channel_url: str,
    api_key: str,
    *,
    http_get=httpx.get,
    timeout: int = 20,
) -> YouTubeChannel:
    identifier = extract_channel_handle(channel_url)
    params = {
        "part": "id,snippet,contentDetails",
        "key": api_key,
    }
    if "/channel/" in channel_url:
        params["id"] = identifier
    elif identifier.startswith("@"):
        params["forHandle"] = identifier
    else:
        raise ValueError("@handle 또는 /channel/ID 형식의 YouTube 채널 URL이 필요합니다.")

    response = http_get(f"{YOUTUBE_API_BASE}/channels", params=params, timeout=timeout)
    response.raise_for_status()
    items = response.json().get("items", [])
    if not items:
        raise RuntimeError("설정한 YouTube 채널을 찾지 못했습니다.")
    item = items[0]
    return YouTubeChannel(
        channel_id=item["id"],
        title=item["snippet"]["title"],
        uploads_playlist_id=item["contentDetails"]["relatedPlaylists"]["uploads"],
    )


def _parse_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def list_latest_uploads(
    uploads_playlist_id: str,
    api_key: str,
    *,
    limit: int = 5,
    http_get=httpx.get,
    timeout: int = 20,
) -> list[YouTubeVideoCandidate]:
    response = http_get(
        f"{YOUTUBE_API_BASE}/playlistItems",
        params={
            "part": "snippet,contentDetails",
            "playlistId": uploads_playlist_id,
            "maxResults": min(max(limit, 1), 50),
            "key": api_key,
        },
        timeout=timeout,
    )
    response.raise_for_status()
    videos = []
    for item in response.json().get("items", []):
        snippet = item["snippet"]
        thumbnails = snippet.get("thumbnails", {})
        thumbnail = next(
            (
                thumbnails[name]["url"]
                for name in ("medium", "high", "default")
                if name in thumbnails
            ),
            None,
        )
        videos.append(
            YouTubeVideoCandidate(
                video_id=item["contentDetails"]["videoId"],
                title=snippet["title"],
                published_at=_parse_datetime(snippet["publishedAt"]),
                thumbnail_url=thumbnail,
            )
        )
    return videos


def list_video_details(
    video_ids: list[str],
    api_key: str,
    *,
    http_get=httpx.get,
    http_head=httpx.head,
    timeout: int = 20,
) -> list[YouTubeVideoCandidate]:
    if not video_ids:
        return []
    response = http_get(
        f"{YOUTUBE_API_BASE}/videos",
        params={
            "part": "snippet,contentDetails,statistics",
            "id": ",".join(video_ids[:50]),
            "key": api_key,
        },
        timeout=timeout,
    )
    response.raise_for_status()
    videos = []
    for item in response.json().get("items", []):
        snippet = item["snippet"]
        statistics = item.get("statistics", {})
        duration_seconds = parse_duration_seconds(item.get("contentDetails", {}).get("duration", ""))
        video_format, format_reason = classify_video_format(
            item["id"], http_head=http_head, timeout=timeout
        )
        thumbnails = snippet.get("thumbnails", {})
        thumbnail = next(
            (
                thumbnails[name]["url"]
                for name in ("medium", "high", "default")
                if name in thumbnails
            ),
            None,
        )
        videos.append(
            YouTubeVideoCandidate(
                video_id=item["id"],
                title=snippet["title"],
                published_at=_parse_datetime(snippet["publishedAt"]),
                thumbnail_url=thumbnail,
                view_count=int(statistics["viewCount"])
                if "viewCount" in statistics
                else None,
                comment_count=int(statistics["commentCount"])
                if "commentCount" in statistics
                else None,
                duration_seconds=duration_seconds,
                video_format=video_format,
                format_reason=format_reason,
            )
        )
    return videos


def _parse_comment_threads(payload: dict) -> list[YouTubeCommentCandidate]:
    comments = []
    for item in payload.get("items", []):
        thread_snippet = item.get("snippet", {})
        top_level = thread_snippet.get("topLevelComment", {})
        snippet = top_level.get("snippet", {})
        comment_id = top_level.get("id")
        video_id = thread_snippet.get("videoId")
        if not comment_id or not video_id:
            continue
        author_channel = snippet.get("authorChannelId") or {}
        published_at = _parse_datetime(snippet["publishedAt"])
        comments.append(
            YouTubeCommentCandidate(
                comment_id=comment_id,
                video_id=video_id,
                author_channel_id=author_channel.get("value"),
                author_display_name=snippet.get("authorDisplayName", "알 수 없음"),
                author_channel_url=snippet.get("authorChannelUrl"),
                text=snippet.get("textOriginal") or snippet.get("textDisplay", ""),
                like_count=int(snippet.get("likeCount", 0)),
                published_at=published_at,
                updated_at=_parse_datetime(snippet.get("updatedAt") or snippet["publishedAt"]),
            )
        )
    return comments


def _list_comment_threads(
    api_key: str,
    filter_params: dict[str, str],
    *,
    max_pages: int,
    http_get,
    timeout: int,
) -> list[YouTubeCommentCandidate]:
    comments = []
    page_token = None
    for _ in range(max_pages):
        params = {
            "part": "snippet",
            "order": "time",
            "maxResults": 100,
            "textFormat": "plainText",
            "key": api_key,
            **filter_params,
        }
        if page_token:
            params["pageToken"] = page_token
        response = http_get(
            f"{YOUTUBE_API_BASE}/commentThreads",
            params=params,
            timeout=timeout,
        )
        response.raise_for_status()
        payload = response.json()
        comments.extend(_parse_comment_threads(payload))
        page_token = payload.get("nextPageToken")
        if not page_token:
            break
    return comments


def list_video_comments(
    video_id: str,
    api_key: str,
    *,
    max_pages: int = 3,
    http_get=httpx.get,
    timeout: int = 20,
) -> list[YouTubeCommentCandidate]:
    return _list_comment_threads(
        api_key,
        {"videoId": video_id},
        max_pages=max_pages,
        http_get=http_get,
        timeout=timeout,
    )


def list_channel_comments(
    channel_id: str,
    api_key: str,
    *,
    max_pages: int = 1,
    http_get=httpx.get,
    timeout: int = 20,
) -> list[YouTubeCommentCandidate]:
    return _list_comment_threads(
        api_key,
        {"allThreadsRelatedToChannelId": channel_id},
        max_pages=max_pages,
        http_get=http_get,
        timeout=timeout,
    )
