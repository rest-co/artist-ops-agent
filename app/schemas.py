from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class WikiDocumentCreate(BaseModel):
    name: str
    url: HttpUrl
    enabled: bool = True


class WikiDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    url: str
    enabled: bool
    last_checked_at: datetime | None


class WikiCheckOut(BaseModel):
    document_id: int
    document_name: str
    status: str
    snapshot_id: int
    changed: bool
    change_id: int | None = None
    summary: str
    importance: str | None = None
    needs_review: bool = False
    review_items: list[str] = []


class WikiSnapshotImport(BaseModel):
    sections: dict[str, str]


class WikiAskRequest(BaseModel):
    document_id: int
    question: str


class UnifiedAgentRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    conversation_id: str | None = None
    context: dict = Field(default_factory=dict)


class AdminLoginRequest(BaseModel):
    password: str


class WikiChangeOut(BaseModel):
    id: int
    document_id: int
    document_name: str
    detected_at: datetime
    changes: list[dict]
    summary: str
    importance: str
    category: str
    reason: str
    needs_review: bool
    review_items: list[str]
    llm_status: str


class NewsRagIndexRequest(BaseModel):
    rebuild: bool = False
    replace_existing: bool = False


class ReviewDecisionRequest(BaseModel):
    status: str
    note: str | None = None


class WeeklyPlanRequest(BaseModel):
    days: int = Field(default=7, ge=1, le=30)


class NewsRagIndexOut(BaseModel):
    indexed_articles: int
    indexed_chunks: int
    skipped_articles: int


class NewsRagSearchRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    top_k: int = Field(default=10, ge=1, le=20)
    include_group_articles: bool = False


class NewsRagArticleOut(BaseModel):
    article_id: int
    news_group_id: int
    title: str
    pub_date: str
    link: str
    summary: str
    matched_chunks: list[int] = []


class NewsRagSearchOut(BaseModel):
    question: str
    answer: str
    articles: list[NewsRagArticleOut]
    group_articles: list[NewsRagArticleOut]
