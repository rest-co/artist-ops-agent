from fastapi.testclient import TestClient

from app.main import app


def test_dashboard_page_and_overview_are_available():
    with TestClient(app) as client:
        home = client.get("/")
        page = client.get("/wiki")
        overview = client.get("/wiki/overview/1")

    assert home.status_code == 200
    assert "뉴스, YouTube 반응, 문서 변경의 최신 저장 결과" in home.text
    assert page.status_code == 200
    assert "A아티스트 콘텐츠 모니터" in page.text
    assert overview.status_code == 200
    assert overview.json()["document"]["name"] == "A아티스트"


def test_pages_are_not_served_from_the_browser_cache_without_asking():
    """옛 HTML 이 캐시에 남으면 그 HTML 이 가리키는 옛 CSS 까지 같이 산다."""
    with TestClient(app) as client:
        for path in ("/", "/wiki", "/news", "/youtube"):
            assert client.get(path).headers["cache-control"] == "no-cache", path
