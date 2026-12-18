import pytest

from app.config import get_settings
from app.services.collection_queue import reset_for_tests


@pytest.fixture(autouse=True)
def isolate_collection_queue():
    reset_for_tests()
    yield
    reset_for_tests()


@pytest.fixture
def in_app_scheduler_enabled(monkeypatch):
    """앱 내부 스케줄러를 켠 상태를 만든다.

    실제 운영에서는 Windows 작업 스케줄러가 시각을 지키므로 이 설정은 꺼져 있다.
    그래도 켰을 때 어떤 일정으로 구성되는지는 확인해 둔다.
    """
    monkeypatch.setenv("NEWS_SCHEDULER_ENABLED", "true")
    monkeypatch.setenv("YOUTUBE_SCHEDULER_ENABLED", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()