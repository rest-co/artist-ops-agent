from functools import partial

from sqlalchemy.orm import Session

from app.config import Settings
from app.services.youtube_analysis import analyze_comment_batch
from app.services.youtube_service import sync_active_video, sync_historical_comments
from app.services.youtube_sources import list_video_details, resolve_channel


def _configured_analyzer(settings: Settings):
    return partial(
        analyze_comment_batch,
        timeout=settings.youtube_analysis_timeout_seconds,
        provider=settings.llm_provider,
    )


def execute_active_sync(db: Session, settings: Settings, video_format: str | None = None):
    _, base_url, model = settings.generation_endpoint(settings.youtube_ollama_model)
    return sync_active_video(
        db,
        api_key=settings.youtube_api_key,
        channel_url=settings.youtube_channel_url,
        ollama_base_url=base_url,
        ollama_model=model,
        analysis_batch_size=settings.youtube_analysis_batch_size,
        analyzer=_configured_analyzer(settings),
        detail_lister=list_video_details,
        video_format=video_format,
    )


def execute_historical_sync(db: Session, settings: Settings, video_format: str | None = None):
    _, base_url, model = settings.generation_endpoint(settings.youtube_ollama_model)
    channel = resolve_channel(
        settings.youtube_channel_url,
        settings.youtube_api_key,
    )
    return sync_historical_comments(
        db,
        api_key=settings.youtube_api_key,
        channel_id=channel.channel_id,
        channel_title=channel.title,
        ollama_base_url=base_url,
        ollama_model=model,
        analysis_batch_size=settings.youtube_analysis_batch_size,
        analyzer=_configured_analyzer(settings),
        video_format=video_format,
    )
