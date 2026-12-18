from datetime import datetime

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import NewsArticle, NewsRun
from app.services.admin_auth import require_admin


def build_news_client():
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


def test_news_overview_returns_latest_run_and_articles():
    client, engine = build_news_client()
    with Session(engine) as db:
        run = NewsRun(
            keyword="A아티스트",
            window_start=datetime(2026, 8, 2, 0, 0),
            window_end=datetime(2026, 8, 3, 0, 0),
            status="completed",
            found_count=1,
            saved_count=1,
            summarized_count=1,
            completed_at=datetime(2026, 8, 3, 0, 5),
        )
        db.add(run)
        db.flush()
        db.add(
            NewsArticle(
                run_id=run.id,
                title="A아티스트, 새 디지털 싱글 발표",
                description="신곡 발표 소식",
                link="https://news.example/1",
                original_link="https://publisher.example/1",
                published_at=datetime(2026, 8, 2, 9, 30),
                body="기사 본문",
                summary="A아티스트이 새 디지털 싱글을 발표했다.",
            )
        )
        db.add(
            NewsArticle(
                run_id=run.id,
                title="무관 기사",
                description="다른 인물 소식",
                link="https://news.example/irrelevant",
                original_link=None,
                published_at=datetime(2026, 8, 2, 9, 0),
                body="기사 본문",
                summary="A아티스트 관련 내용 없음",
            )
        )
        db.commit()

    with client:
        response = client.get("/news/overview")
    app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "completed"
    assert payload["window_start"].startswith("2026-08-02T00:00:00")
    assert payload["window_end"].startswith("2026-08-03T00:00:00")
    assert payload["found_count"] == 1
    assert payload["articles"][0]["title"] == "A아티스트, 새 디지털 싱글 발표"
    assert payload["articles"][0]["summary"] == "A아티스트이 새 디지털 싱글을 발표했다."
    assert [article["title"] for article in payload["articles"]] == ["A아티스트, 새 디지털 싱글 발표"]


def test_news_overview_returns_related_articles_under_representative_cluster():
    client, engine = build_news_client()
    with Session(engine) as db:
        run = NewsRun(
            keyword="A아티스트",
            window_start=datetime(2026, 8, 4, 0, 0),
            window_end=datetime(2026, 8, 5, 0, 0),
            status="completed",
        )
        db.add(run)
        db.flush()
        representative = NewsArticle(
            run_id=run.id,
            title="주우재·A아티스트, 우리들의 발라드2 합류",
            description="탑백귀 대표단 합류",
            link="https://news.example/representative",
            original_link=None,
            published_at=datetime(2026, 8, 4, 18, 0),
            summary="대표 기사 요약",
        )
        db.add(representative)
        db.flush()
        db.add_all(
            [
                NewsArticle(
                    run_id=run.id,
                    title="주우재XA아티스트, 우발라2 대표단 확정",
                    description="우리들의 발라드2 합류",
                    link="https://news.example/related",
                    original_link=None,
                    published_at=datetime(2026, 8, 4, 17, 0),
                    representative_article_id=representative.id,
                    summary="관련 기사 요약",
                ),
                NewsArticle(
                    run_id=run.id,
                    title="임영웅, 산골총각 영웅 마지막회",
                    description="별도 이슈",
                    link="https://news.example/unrelated",
                    original_link=None,
                    published_at=datetime(2026, 8, 4, 16, 0),
                    summary="별도 기사 요약",
                ),
            ]
        )
        db.commit()

    with client:
        response = client.get("/news/overview")
    app.dependency_overrides.clear()

    assert response.status_code == 200
    clusters = response.json()["clusters"]
    assert [(cluster["representative"]["id"], cluster["article_count"]) for cluster in clusters] == [
        (1, 2),
        (3, 1),
    ]
    assert [article["id"] for article in clusters[0]["articles"]] == [1, 2]


def test_run_news_endpoint_enqueues_collection(monkeypatch):
    import app.routers.news as news_router
    client, _ = build_news_client()
    monkeypatch.setattr(
        news_router,
        "get_settings",
        lambda: type(
            "Settings",
            (),
            {"naver_api_client_id": "client", "naver_api_client_secret": "secret"},
        )(),
        raising=False,
    )

    with client:
        response = client.post("/news/run")
    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["kind"] == "news"
    assert response.json()["status"] == "queued"
    assert response.json()["position"] >= 1
