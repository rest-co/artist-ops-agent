from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship, synonym

from app.database import Base
from app.timezone import now_kst


def utcnow() -> datetime:
    return now_kst()


class WikiDocument(Base):
    __tablename__ = "wiki_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    url: Mapped[str] = mapped_column(Text, unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    snapshots: Mapped[list["WikiSnapshot"]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )
    changes: Mapped[list["WikiChange"]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )


class WikiDocumentLink(Base):
    __tablename__ = "wiki_document_links"
    __table_args__ = (
        UniqueConstraint(
            "parent_document_id",
            "child_document_id",
            name="uq_wiki_document_link_pair",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    parent_document_id: Mapped[int] = mapped_column(
        ForeignKey("wiki_documents.id"), index=True
    )
    child_document_id: Mapped[int] = mapped_column(
        ForeignKey("wiki_documents.id"), index=True
    )
    depth: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class WikiSnapshot(Base):
    __tablename__ = "wiki_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("wiki_documents.id"), index=True)
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    sections_json: Mapped[str] = mapped_column(Text)
    normalized_content: Mapped[str] = mapped_column(Text)

    document: Mapped[WikiDocument] = relationship(back_populates="snapshots")


class WikiChange(Base):
    __tablename__ = "wiki_changes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("wiki_documents.id"), index=True)
    previous_snapshot_id: Mapped[int] = mapped_column(ForeignKey("wiki_snapshots.id"))
    current_snapshot_id: Mapped[int] = mapped_column(ForeignKey("wiki_snapshots.id"))
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    changes_json: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text)
    importance: Mapped[str] = mapped_column(String(20), default="unknown")
    category: Mapped[str] = mapped_column(String(50), default="other")
    reason: Mapped[str] = mapped_column(Text, default="")
    review_items_json: Mapped[str] = mapped_column(Text, default="[]")
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False)
    llm_status: Mapped[str] = mapped_column(String(30), default="not_run")

    document: Mapped[WikiDocument] = relationship(back_populates="changes")


class WikiChunk(Base):
    __tablename__ = "wiki_chunks"
    __table_args__ = (
        UniqueConstraint("snapshot_id", "chunk_index", name="uq_wiki_chunk_position"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("wiki_documents.id"), index=True)
    snapshot_id: Mapped[int] = mapped_column(ForeignKey("wiki_snapshots.id"), index=True)
    section: Mapped[str] = mapped_column(String(500), index=True)
    content: Mapped[str] = mapped_column(Text)
    chunk_index: Mapped[int] = mapped_column(Integer)
    embedding_json: Mapped[str] = mapped_column(Text)
    embedding_model: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class NewsRun(Base):
    __tablename__ = "news_runs"
    __table_args__ = (
        UniqueConstraint("keyword", "window_start", "window_end", name="uq_news_run_window"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    keyword: Mapped[str] = mapped_column(String(200), index=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(30), default="running", index=True)
    found_count: Mapped[int] = mapped_column(Integer, default=0)
    saved_count: Mapped[int] = mapped_column(Integer, default=0)
    summarized_count: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    articles: Mapped[list["NewsArticle"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class NewsMailLog(Base):
    """수집 1회당 메일 1통. 재시도로 같은 날짜가 두 번 나가지 않게 한다."""

    __tablename__ = "news_mail_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("news_runs.id"), unique=True, index=True
    )
    recipients: Mapped[str] = mapped_column(Text)
    article_count: Mapped[int] = mapped_column(Integer, default=0)
    group_count: Mapped[int] = mapped_column(Integer, default=0)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class NewsArticle(Base):
    __tablename__ = "news_articles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("news_runs.id"), index=True)
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str] = mapped_column(Text, unique=True)
    original_link: Mapped[str | None] = mapped_column(Text, nullable=True)
    pub_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    representative_news_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # Backward-compatible Python names; the database uses the PostgreSQL names.
    published_at = synonym("pub_date")
    summary = synonym("content")
    representative_article_id = synonym("representative_news_id")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )

    run: Mapped[NewsRun] = relationship(back_populates="articles")


class NewsChunk(Base):
    """기사 조각의 임베딩. app.db 안에 둔다(ADR-0037).

    벡터는 float32 를 이어붙인 BLOB 이다. 위키처럼 JSON 문자열로 두면 검색할
    때마다 전부 `json.loads` 해야 하는데, 6,175개 기준 978ms 가 들었다. BLOB 은
    `numpy.frombuffer` 한 번이라 1ms 다.

    조각 본문과 기사 제목·링크는 넣지 않는다. `article_id` 로 조인하면 나오고,
    사본을 두면 원본과 어긋난다. chroma 가 그래서 48건을 잃었다.
    """

    __tablename__ = "news_chunks"
    __table_args__ = (
        UniqueConstraint("article_id", "chunk_index", name="uq_news_chunk_position"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    article_id: Mapped[int] = mapped_column(
        ForeignKey("news_articles.id", ondelete="CASCADE"), index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer)
    embedding: Mapped[bytes] = mapped_column(LargeBinary)
    embedding_model: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class YouTubeVideo(Base):
    __tablename__ = "youtube_videos"

    video_id: Mapped[str] = mapped_column(String(50), primary_key=True)
    channel_id: Mapped[str] = mapped_column(String(100), index=True)
    channel_title: Mapped[str] = mapped_column(String(300))
    title: Mapped[str] = mapped_column(Text)
    thumbnail_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    monitoring_status: Mapped[str] = mapped_column(
        String(20), default="closed", index=True
    )
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    view_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    public_comment_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    video_format: Mapped[str] = mapped_column(String(20), default="unknown", index=True)
    format_reason: Mapped[str] = mapped_column(String(30), default="unclassified")
    last_comment_collected_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class YouTubeVideoMetric(Base):
    __tablename__ = "youtube_video_metrics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    video_id: Mapped[str] = mapped_column(
        ForeignKey("youtube_videos.video_id"), index=True
    )
    view_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    public_comment_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class YouTubeCommentAuthor(Base):
    __tablename__ = "youtube_comment_authors"

    author_channel_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    latest_display_name: Mapped[str] = mapped_column(String(300))
    channel_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    total_comment_count: Mapped[int] = mapped_column(Integer, default=0)
    suspected_abusive_count: Mapped[int] = mapped_column(Integer, default=0)
    review_status: Mapped[str] = mapped_column(
        String(30), default="normal", index=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)


class YouTubeCollectionRun(Base):
    __tablename__ = "youtube_collection_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scope: Mapped[str] = mapped_column(String(30), index=True)
    status: Mapped[str] = mapped_column(String(30), default="running", index=True)
    channel_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    video_id: Mapped[str | None] = mapped_column(
        ForeignKey("youtube_videos.video_id"), nullable=True, index=True
    )
    found_count: Mapped[int] = mapped_column(Integer, default=0)
    saved_count: Mapped[int] = mapped_column(Integer, default=0)
    analyzed_count: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class YouTubeComment(Base):
    __tablename__ = "youtube_comments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    comment_id: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    video_id: Mapped[str] = mapped_column(
        ForeignKey("youtube_videos.video_id"), index=True
    )
    author_channel_id: Mapped[str | None] = mapped_column(
        ForeignKey("youtube_comment_authors.author_channel_id"),
        nullable=True,
        index=True,
    )
    author_display_name: Mapped[str] = mapped_column(String(300))
    author_channel_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    text: Mapped[str] = mapped_column(Text)
    like_count: Mapped[int] = mapped_column(Integer, default=0)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    sentiment: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    category: Mapped[str | None] = mapped_column(String(30), nullable=True, index=True)
    risk_level: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    abuse_type: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    keywords_json: Mapped[str] = mapped_column(Text, default="[]")
    analysis_status: Mapped[str] = mapped_column(
        String(30), default="pending", index=True
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[str] = mapped_column(String(100), index=True)
    document_id: Mapped[int | None] = mapped_column(
        ForeignKey("wiki_documents.id"), nullable=True, index=True
    )
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)
    sources_json: Mapped[str] = mapped_column(Text, default="[]")
    tool_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class AgentAlert(Base):
    __tablename__ = "agent_alerts"
    __table_args__ = (UniqueConstraint("dedupe_key", name="uq_agent_alert_dedupe_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(30), index=True)
    severity: Mapped[str] = mapped_column(String(20), default="info", index=True)
    title: Mapped[str] = mapped_column(String(300))
    message: Mapped[str] = mapped_column(Text)
    dedupe_key: Mapped[str] = mapped_column(String(300))
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class ReviewTask(Base):
    __tablename__ = "review_tasks"
    __table_args__ = (UniqueConstraint("target_type", "target_id", name="uq_review_task_target"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    target_type: Mapped[str] = mapped_column(String(30), index=True)
    target_id: Mapped[str] = mapped_column(String(100), index=True)
    title: Mapped[str] = mapped_column(String(300))
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)

