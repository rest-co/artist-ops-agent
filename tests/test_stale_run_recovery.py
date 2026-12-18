"""죽은 실행이 `running`으로 남아 다음 수집을 막는 일을 막는다.

배경: docs/retrospectives/stuck-running-run-blocks-collection.md
"""

from datetime import timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import NewsRun, YouTubeCollectionRun
from app.services import collection_queue
from app.timezone import now_kst


def _session_factory():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,  # 메모리 DB는 연결이 끊기면 사라진다
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def test_stale_running_run_is_failed_but_live_one_is_left_alone(monkeypatch):
    factory = _session_factory()
    monkeypatch.setattr(collection_queue, "SessionLocal", factory)
    now = now_kst()
    with factory() as db:
        db.add_all(
            [
                NewsRun(
                    keyword="A아티스트",
                    window_start=now - timedelta(days=2),
                    window_end=now - timedelta(days=1),
                    status="running",
                    started_at=now - timedelta(hours=5),
                ),
                NewsRun(
                    keyword="A아티스트",
                    window_start=now - timedelta(days=1),
                    window_end=now,
                    status="running",
                    started_at=now - timedelta(minutes=10),
                ),
                YouTubeCollectionRun(
                    scope="active_video",
                    status="running",
                    started_at=now - timedelta(hours=5),
                ),
            ]
        )
        db.commit()

    assert collection_queue.recover_interrupted_runs(older_than_minutes=180) == 2

    with factory() as db:
        statuses = sorted(run.status for run in db.query(NewsRun).all())
        assert statuses == ["failed", "running"]
        assert db.query(YouTubeCollectionRun).one().status == "failed"

    # 앱이 막 시작한 시점에는 살아 있는 실행이 없으므로 전부 넘긴다.
    assert collection_queue.recover_interrupted_runs() == 1
    with factory() as db:
        assert all(run.status == "failed" for run in db.query(NewsRun).all())
