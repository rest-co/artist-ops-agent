from app.services.wiki_scraper import _agent_rules, _path_allowed, parse_wiki_html


NAMU_STYLE_ROBOTS = """
User-agent: *
Disallow: /
Allow: /$
Allow: /w/
Allow: /history/
"""


def test_parse_wiki_html_builds_section_snapshot():
    html = """
    <html><body><main>
      <h1>A아티스트</h1>
      <h2>개요</h2><p>대한민국의 가수다.</p>
      <h2>활동</h2><p>새 공연을 발표했다.</p>
      <script>ignored()</script>
    </main></body></html>
    """

    result = parse_wiki_html(html)

    assert result.title == "A아티스트"
    assert result.sections == {
        "개요": "대한민국의 가수다.",
        "활동": "새 공연을 발표했다.",
    }
    assert len(result.content_hash) == 64


def test_parse_wiki_html_collects_only_explicit_detail_links():
    html = """
    <html><body><main>
      <h1>A아티스트</h1>
      <h2>논란</h2>
      <p>자세한 내용은 <a href="/w/A아티스트/논란%20및%20사건%20사고">A아티스트/논란 및 사건 사고</a> 문서를 참고하십시오.</p>
      <p><a href="/w/데뷔오디션">데뷔오디션</a>에도 출연했다.</p>
    </main></body></html>
    """

    result = parse_wiki_html(html, source_url="https://namu.wiki/w/A아티스트")

    assert [(link.title, link.url) for link in result.detail_links] == [
        (
            "A아티스트/논란 및 사건 사고",
            "https://namu.wiki/w/A아티스트/논란%20및%20사건%20사고",
        )
    ]


def test_parse_wiki_html_stops_before_site_footer():
    html = """
    <html><body><main>
      <h1>A아티스트/논란 및 사건 사고</h1>
      <h2>사건</h2>
      <p>정보통신망법 관련 사건의 실제 본문이다.</p>
      <div class="custom-footer">
        <p>이 저작물은 CC BY-NC-SA 2.0 KR에 따라 이용할 수 있습니다.</p>
        <p>This site is protected by reCAPTCHA and the Google Privacy Policy.</p>
      </div>
    </main></body></html>
    """

    result = parse_wiki_html(html)

    assert result.sections == {"사건": "정보통신망법 관련 사건의 실제 본문이다."}


def test_parse_wiki_html_collects_wiki_paragraph_divs():
    """나무위키 서술 본문은 p가 아니라 div.wiki-paragraph에 들어 있다."""
    html = """
    <html><body><main>
      <h1>A아티스트/논란 및 사건 사고</h1>
      <h2>유사성 논란</h2>
      <div class="wiki-paragraph">대표곡이 발표된 뒤 유사성 시비에 휘말렸다.</div>
      <div class="wiki-paragraph">이후 상대 측이 입장을 밝혔다.</div>
    </main></body></html>
    """

    result = parse_wiki_html(html)

    assert result.sections == {
        "유사성 논란": "대표곡이 발표된 뒤 유사성 시비에 휘말렸다.\n이후 상대 측이 입장을 밝혔다."
    }


def test_parse_wiki_html_counts_nested_blocks_once():
    html = """
    <html><body><main>
      <h2>사건</h2>
      <div class="wiki-paragraph">바깥 문단 <p>안쪽 문단</p></div>
    </main></body></html>
    """

    result = parse_wiki_html(html)

    assert result.sections == {"사건": "바깥 문단 안쪽 문단"}


def test_parse_wiki_html_keeps_reading_after_site_boilerplate():
    """저작권 문구가 문서 중간에 나와도 뒤의 본문을 잃지 않는다."""
    html = """
    <html><body><main>
      <h2>개요</h2>
      <div class="wiki-paragraph">이 저작물은 CC BY-NC-SA 2.0 KR에 따라 이용할 수 있습니다.</div>
      <h2>사건</h2>
      <div class="wiki-paragraph">저작권 문구 뒤에 나오는 실제 본문이다.</div>
    </main></body></html>
    """

    result = parse_wiki_html(html)

    assert result.sections == {"사건": "저작권 문구 뒤에 나오는 실제 본문이다."}


def test_path_allowed_prefers_longer_allow_over_earlier_disallow():
    """`Disallow: /` 뒤에 오는 `Allow: /w/`가 문서 경로를 다시 열어준다.

    표준 라이브러리 파서는 첫 일치에서 멈춰 문서 수집을 전부 막았다.
    """
    rules = _agent_rules(NAMU_STYLE_ROBOTS, "ArtistOpsMonitor/0.1")

    assert _path_allowed(rules, "https://namu.wiki/w/%EC%98%88%EC%8B%9C%EB%AC%B8%EC%84%9C") is True
    assert _path_allowed(rules, "https://namu.wiki/history/roy-kim") is True
    assert _path_allowed(rules, "https://namu.wiki/edit/roy-kim") is False


def test_path_allowed_treats_trailing_dollar_as_exact_match():
    rules = _agent_rules(NAMU_STYLE_ROBOTS, "ArtistOpsMonitor/0.1")

    assert _path_allowed(rules, "https://namu.wiki/") is True
    assert _path_allowed(rules, "https://namu.wiki/member") is False


def test_agent_rules_prefers_named_group_over_wildcard():
    robots = """
    User-agent: *
    Allow: /w/

    User-agent: ArtistOpsMonitor
    Disallow: /w/
    """

    assert _path_allowed(_agent_rules(robots, "ArtistOpsMonitor/0.1"), "https://namu.wiki/w/x") is False
    assert _path_allowed(_agent_rules(robots, "OtherBot/1.0"), "https://namu.wiki/w/x") is True
