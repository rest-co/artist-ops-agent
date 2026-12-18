from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from app.config import get_settings
from app.database import Base, SessionLocal, engine
from app.models import WikiDocument
from app.routers.agent import router as agent_router
from app.routers.news import router as news_router
from app.routers.news_rag import router as news_rag_router
from app.routers.operations import router as operations_router
from app.routers.wiki import router as wiki_router
from app.routers.youtube import router as youtube_router
from app.scheduler import build_scheduler
from app.services.collection_queue import recover_interrupted_runs


ARTIST_WIKI_URL = "https://namu.wiki/w/%EC%98%88%EC%8B%9C%EB%AC%B8%EC%84%9C"


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(engine)
    recover_interrupted_runs()
    with SessionLocal() as db:
        exists = db.scalar(select(WikiDocument).where(WikiDocument.name == "A아티스트"))
        if exists is None:
            db.add(WikiDocument(name="A아티스트", url=ARTIST_WIKI_URL, enabled=True))
            db.commit()

    scheduler = None
    settings = get_settings()
    if (
        settings.wiki_scheduler_enabled
        or settings.news_scheduler_enabled
        or settings.youtube_scheduler_enabled
    ):
        scheduler = build_scheduler()
        scheduler.start()
    yield
    if scheduler:
        scheduler.shutdown(wait=False)


app = FastAPI(
    title="Artist Operations Agent",
    description="나무위키 문서 변경 감지 MVP",
    version="0.2.0",
    lifespan=lifespan,
)
app.include_router(wiki_router)
app.include_router(agent_router)
app.include_router(news_router)
app.include_router(news_rag_router)
app.include_router(operations_router)
app.include_router(youtube_router)
static_dir = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=static_dir), name="static")


def _page(name: str) -> FileResponse:
    """화면 HTML 은 매번 서버에 물어보게 한다.

    캐시 지시가 없으면 브라우저가 알아서 옛 HTML 을 꺼내 쓴다. 그 HTML 이 옛
    `styles.css?v=` 를 가리키므로 버전 번호를 올려도 화면이 안 바뀐다. ETag 가
    붙어 있어 내용이 그대로면 304 로 끝난다.
    """
    return FileResponse(static_dir / name, headers={"Cache-Control": "no-cache"})


@app.get("/", include_in_schema=False)
def dashboard():
    return _page("home.html")


@app.get("/wiki", include_in_schema=False)
def wiki_dashboard():
    return _page("index.html")


@app.get("/news", include_in_schema=False)
def news_dashboard():
    return _page("news.html")


@app.get("/youtube", include_in_schema=False)
def youtube_dashboard():
    return _page("youtube.html")


@app.get("/health")
def health():
    return {"status": "ok"}
