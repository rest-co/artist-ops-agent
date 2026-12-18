from pathlib import Path


PROJECT_ROOT = Path(__file__).parents[1]


def test_news_frontend_keeps_chat_and_removes_duplicate_search_panel():
    html = (PROJECT_ROOT / "app" / "static" / "news.html").read_text(encoding="utf-8")
    source = (PROJECT_ROOT / "app" / "static" / "news.js").read_text(encoding="utf-8")

    assert 'id="newsRagForm"' not in html
    assert 'id="newsChatOpen"' in html
    assert 'id="newsChatForm"' in html
    assert 'id="newsChatInput"' in html
    assert 'id="newsChatMessages"' in html
    assert "function sendNewsChatMessage" in source
    assert 'fetch("/api/agent/chat"' in source
    assert 'context: { page: "news" }' in source
    assert '$("#newsChatForm").addEventListener' in source
