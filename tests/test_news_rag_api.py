from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app


def build_client():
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
    return TestClient(app)


def test_news_rag_search_endpoint_returns_articles_and_group_articles(monkeypatch):
    import app.routers.news_rag as news_rag_router

    monkeypatch.setattr(
        news_rag_router,
        "embed_news_texts",
        lambda texts, *_: [[0.1] for _ in texts],
    )
    monkeypatch.setattr(
        news_rag_router,
        "answer_news_question",
        lambda *_args, **_kwargs: {
            "answer": "2026년 7월 21일에 신곡 기사가 확인됩니다.",
            "articles": [
                {
                    "article_id": 1,
                    "news_group_id": 1,
                    "title": "A아티스트 신곡 기사",
                    "pub_date": "2026-07-21T09:00:00",
                    "link": "https://news.example/1",
                    "summary": "신곡 요약",
                    "matched_chunks": [0],
                }
            ],
            "group_articles": [],
        },
    )
    client = build_client()

    with client:
        response = client.post(
            "/api/news-rag/search",
            json={"question": "A아티스트 신곡 관련 뉴스가 언제 나왔어?", "top_k": 5},
        )
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["articles"][0]["article_id"] == 1
    assert response.json()["answer"].startswith("2026년 7월 21일")


def test_news_rag_index_endpoint_returns_incremental_index_counts(monkeypatch):
    import app.routers.news_rag as news_rag_router

    monkeypatch.setattr(
        news_rag_router,
        "index_news_articles",
        lambda *_args, **_kwargs: {
            "indexed_articles": 2,
            "indexed_chunks": 3,
            "skipped_articles": 5,
        },
    )
    client = build_client()

    with client:
        response = client.post("/api/news-rag/index", json={"rebuild": False})
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {
        "indexed_articles": 2,
        "indexed_chunks": 3,
        "skipped_articles": 5,
    }
