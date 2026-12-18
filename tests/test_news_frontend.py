import re
from pathlib import Path


PROJECT_ROOT = Path(__file__).parents[1]


def test_news_frontend_renders_related_news_clusters_and_expandable_articles():
    source = (PROJECT_ROOT / "app" / "static" / "news.js").read_text(encoding="utf-8")

    assert "function renderClusters" in source
    assert "연관 뉴스" in source
    assert "관련 기사" in source
    assert "cluster.article_count" in source
    assert "cluster.articles" in source
    assert "renderClusters(data.clusters" in source

    html = (PROJECT_ROOT / "app" / "static" / "news.html").read_text(encoding="utf-8")
    # 캐시 무효화 쿼리가 붙어 있는지만 본다. 번호를 그대로 적어두면 스타일을
    # 고칠 때마다 이 테스트가 깨진다.
    assert re.search(r"/static/styles\.css\?v=\d+", html)
    assert re.search(r"/static/news\.js\?v=\d+", html)
