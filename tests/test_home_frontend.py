import re
from pathlib import Path


def test_home_frontend_links_to_each_agent_and_reads_existing_overviews():
    html = Path("app/static/home.html").read_text(encoding="utf-8")
    javascript = Path("app/static/home.js").read_text(encoding="utf-8")
    styles = Path("app/static/styles.css").read_text(encoding="utf-8")

    assert 'href="/news"' in html
    assert 'href="/youtube"' in html
    assert 'href="/wiki"' in html
    assert 'loadOverview("/news/overview")' in javascript
    assert 'loadOverview("/youtube/overview")' in javascript
    assert ".monitor-row" in styles
    assert 'loadOverview("/wiki/overview/1")' in javascript
    assert 'last_checked_at || data.current_snapshot_at' in javascript
    assert "집계 시각(KST)" in javascript


def test_home_markup_keeps_every_element_the_script_writes_to():
    """화면 골격을 바꿀 때 id 하나만 빠져도 home.js 가 조용히 죽는다."""
    html = Path("app/static/home.html").read_text(encoding="utf-8")
    javascript = Path("app/static/home.js").read_text(encoding="utf-8")

    for element_id in sorted(set(re.findall(r'\$\("#([A-Za-z0-9_]+)"\)', javascript))):
        assert f'id="{element_id}"' in html, element_id
