from pathlib import Path


def test_chat_ui_is_enabled_and_sends_page_context():
    html = Path("app/static/index.html").read_text(encoding="utf-8")
    javascript = Path("app/static/app.js").read_text(encoding="utf-8")

    assert 'id="chatForm"' in html
    assert 'id="chatInput"' in html
    assert 'id="chatMessages"' in html
    assert 'id="chatInput" type="text"' in html
    assert 'id="chatInput" type="text" placeholder="A아티스트 문서에 대해 질문하세요" disabled' not in html
    assert 'fetch("/api/agent/chat"' in javascript
    assert 'document_id: 1' in javascript
    assert 'document_name: "A아티스트"' in javascript


def test_dashboard_renders_document_tree_and_change_document_name():
    html = Path("app/static/index.html").read_text(encoding="utf-8")
    javascript = Path("app/static/app.js").read_text(encoding="utf-8")

    assert 'id="documentTree"' in html
    assert "문서 구조" in html
    assert "A아티스트 문서 요약" not in html
    assert "renderDocumentTree" in javascript
    assert "change.document_name" in javascript
    assert "source.document_name" in javascript
