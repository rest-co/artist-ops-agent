from pathlib import Path


def test_youtube_frontend_keeps_reaction_bars_and_opens_any_classification_evidence():
    source = (Path(__file__).parents[1] / "app" / "static" / "youtube.js").read_text(encoding="utf-8")
    javascript = source
    html = (Path(__file__).parents[1] / "app" / "static" / "youtube.html").read_text(encoding="utf-8")

    assert "function renderReactionEvidence" in source
    assert "reaction-evidence-trigger" in source
    assert "reactionComments" in source
    assert "data-reaction-field" in source
    assert "<details class=\"reaction-evidence\"" not in source
    assert ".slice(0, 10)" in source
    assert "작업을 등록했습니다" in source
    assert "undefined건" not in javascript
    assert 'data-collection-scope="active"' in html
    assert 'data-collection-scope="historical"' in html
    assert 'data-collection-scope="active_video"' not in html
    assert 'data-collection-scope="historical_shorts"' not in html
    assert "async function decideAuthorReview" in source
    assert "/operations/reviews/" in source
    assert "댓글을 많이 단 계정" in html
    assert "savedAuthors" in html
    assert "renderSavedAuthors" in source
    assert "data-author-comments" in source
    assert 'closest(".author-review-item")' in source
    assert "author-meta-secondary" in source

def test_past_videos_are_paged_instead_of_drawn_all_at_once():
    """과거 영상은 348개까지 쌓인다. 전부 그리면 화면이 끝없이 길어진다."""
    source = (Path(__file__).parents[1] / "app" / "static" / "youtube.js").read_text(encoding="utf-8")
    html = (Path(__file__).parents[1] / "app" / "static" / "youtube.html").read_text(encoding="utf-8")
    styles = (Path(__file__).parents[1] / "app" / "static" / "styles.css").read_text(encoding="utf-8")

    assert "const HISTORICAL_PAGE_SIZE = 6;" in source
    assert "function pageWindow" in source
    assert "renderCards(videos.slice(start, start + HISTORICAL_PAGE_SIZE))" in source
    assert 'id="historicalPager"' in html
    assert ".pager button[aria-current=\"page\"]" in styles
    # 유형 제목은 탭이 이미 고른 유형을 또 적으면서 그리드 칸 하나를 먹었다.
    assert "format-group-heading" not in source
