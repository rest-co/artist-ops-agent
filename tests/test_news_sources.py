from datetime import datetime
from zoneinfo import ZoneInfo

from app.services.news_sources import (
    fetch_article_body,
    search_naver_news,
    summarize_news_article,
)


KST = ZoneInfo("Asia/Seoul")


class FakeResponse:
    def __init__(self, items=None, text=""):
        self._items = items or []
        self.text = text
        # 본문 파서는 실제 httpx 응답처럼 바이트를 읽는다 (EUC-KR 매체 때문).
        self.content = text.encode("utf-8")

    def raise_for_status(self):
        return None

    def json(self):
        return {"items": self._items}


def test_search_naver_news_keeps_only_half_open_window_and_cleans_html():
    calls = []

    def fake_get(url, *, headers, params, timeout):
        calls.append((url, headers, params, timeout))
        return FakeResponse(
            [
                {
                    "title": "<b>A아티스트</b> &amp; 새 싱글",
                    "description": "신곡 &quot;발표&quot;",
                    "link": "https://news.example/in-range",
                    "originallink": "https://publisher.example/in-range",
                    "pubDate": "Sun, 02 Aug 2026 14:00:00 +0900",
                },
                {
                    "title": "종료 경계 기사",
                    "description": "제외 대상",
                    "link": "https://news.example/end",
                    "originallink": "https://publisher.example/end",
                    "pubDate": "Mon, 03 Aug 2026 00:00:00 +0900",
                },
                {
                    "title": "시작일 이전 기사",
                    "description": "조회 종료 대상",
                    "link": "https://news.example/old",
                    "originallink": "https://publisher.example/old",
                    "pubDate": "Sat, 01 Aug 2026 23:59:59 +0900",
                },
            ]
        )

    results = search_naver_news(
        "A아티스트",
        datetime(2026, 8, 2, 0, 0, tzinfo=KST),
        datetime(2026, 8, 3, 0, 0, tzinfo=KST),
        client_id="client",
        client_secret="secret",
        http_get=fake_get,
    )

    assert len(results) == 1
    assert results[0].title == "A아티스트 & 새 싱글"
    assert results[0].description == '신곡 "발표"'
    assert results[0].published_at == datetime(2026, 8, 2, 14, 0, tzinfo=KST)
    assert calls[0][2] == {"query": "A아티스트", "display": 100, "start": 1, "sort": "date"}


def test_fetch_article_body_uses_known_selector():
    html = """
    <html><body>
      <nav>메뉴</nav>
      <article id="articleBody"><p>A아티스트이 새 싱글을 발표했다.</p></article>
    </body></html>
    """

    body = fetch_article_body(
        "https://publisher.example/1",
        http_get=lambda *args, **kwargs: FakeResponse(text=html),
    )

    assert body == "A아티스트이 새 싱글을 발표했다."


def test_fetch_article_body_skips_selector_without_keyword_and_uses_next_selector():
    html = """
    <html><body>
      <div class="col-12">무관 컨테이너</div>
      <div id="articleContent"><p>A아티스트이 KB 뮤직파크 페스티벌에 출연한다.</p></div>
    </body></html>
    """

    body = fetch_article_body(
        "https://publisher.example/keyword",
        keyword="A아티스트",
        http_get=lambda *args, **kwargs: FakeResponse(text=html),
    )

    assert body == "A아티스트이 KB 뮤직파크 페스티벌에 출연한다."


def test_fetch_article_body_uses_longest_generic_fallback_when_keyword_selector_misses():
    html = """
    <html><body>
      <div class="content">사이드바 안내</div>
      <main><div class="content"><p>A아티스트이 KB 뮤직파크 페스티벌에 출연한다.</p><p>공식 출연 일정도 공개됐다.</p></div></main>
    </body></html>
    """

    body = fetch_article_body(
        "https://publisher.example/fallback",
        keyword="A아티스트",
        http_get=lambda *args, **kwargs: FakeResponse(text=html),
    )

    assert body == "A아티스트이 KB 뮤직파크 페스티벌에 출연한다.\n공식 출연 일정도 공개됐다."


def test_summarize_news_article_uses_grounded_keyword_prompt():
    captured = {}

    def fake_chat(base_url, model, messages, *, timeout):
        captured.update(base_url=base_url, model=model, messages=messages, timeout=timeout)
        return {"message": {"content": "A아티스트이 새 싱글을 발표했다."}}

    summary = summarize_news_article(
        "기사 본문",
        keyword="A아티스트",
        base_url="http://127.0.0.1:11434",
        model="qwen3:8b",
        chatter=fake_chat,
    )

    assert summary == "A아티스트이 새 싱글을 발표했다."
    assert "기사에 적힌 사실만" in captured["messages"][0]["content"]
    assert "1. 기사 핵심 이슈" in captured["messages"][0]["content"]
    assert "2. 기사에서 확인된 A아티스트 언급" in captured["messages"][0]["content"]
    assert "3. A아티스트 관점 핵심 요약" in captured["messages"][0]["content"]
    assert "기사 처음부터 끝까지" in captured["messages"][0]["content"]
    assert "앨범·음원·뮤직비디오·공연·일정" in captured["messages"][0]["content"]
    assert "농담·비유·홍보 표현" in captured["messages"][0]["content"]
    assert "마사지·귀신 퇴치·클럽 모드" in captured["messages"][0]["content"]
    assert "유머성 홍보 표현" in captured["messages"][0]["content"]
    assert "5~8개" in captured["messages"][0]["content"]
    assert "과거 경력·과거 대표곡은 생략" in captured["messages"][0]["content"]
    assert "기사 본문" in captured["messages"][1]["content"]
    assert captured["timeout"] == 300


def test_fetch_article_body_reads_news_con_container():
    """apparelnews처럼 .news_con에 본문을 담는 매체."""
    html = """
    <html><body>
      <div id="content"><nav>메뉴</nav></div>
      <div class="news_con"><p>BYC가 전속모델 A아티스트과 함께한 화보를 공개한다.</p></div>
    </body></html>
    """

    body = fetch_article_body(
        "https://publisher.example/news_con",
        keyword="A아티스트",
        http_get=lambda *args, **kwargs: FakeResponse(text=html),
    )

    assert body == "BYC가 전속모델 A아티스트과 함께한 화보를 공개한다."


def test_fetch_article_body_reads_tbs_list_container():
    """tbs.seoul.kr 은 본문을 ul > li 에 담는다 (2026-11-28 확인).

    div 만 훑으면 안 걸린다. 레이아웃 div 는 id 를 쓰고 `.content`·`.contents`
    같은 class 는 없어서, 기존 선택자도 generic fallback 도 아무것도 잡지
    못하고 본문 없음으로 끝났다.
    """
    html = """
    <html><body>
      <div id="contents"><div id="wrap"><nav>메뉴</nav></div></div>
      <form class="newsVO"><div class="left"><div class="line-bm">
        <ul class="sub2-text1"><li>A아티스트의 '달리 표현할 수 없어요'를 신청해 주셨어요.</li></ul>
      </div></div></form>
    </body></html>
    """

    body = fetch_article_body(
        "http://tbs.seoul.kr/news/newsView.do?idx_800=1",
        keyword="A아티스트",
        http_get=lambda *args, **kwargs: FakeResponse(text=html),
    )

    assert body == "A아티스트의 '달리 표현할 수 없어요'를 신청해 주셨어요."


def test_fetch_article_body_skips_one_article_when_the_server_disconnects(caplog):
    """언론사 한 곳의 오류가 수집 전체를 죽이지 않아야 한다 (2026-10-01, stoo.com)."""
    import httpx

    def failing_get(*_args, **_kwargs):
        raise httpx.RemoteProtocolError("Server disconnected without sending a response.")

    with caplog.at_level("WARNING"):
        body = fetch_article_body("https://news.example/1", http_get=failing_get)

    assert body is None
    assert "건너뜁니다" in caplog.text


def test_fetch_article_body_reads_euc_kr_pages_without_a_charset_header():
    """EUC-KR인데 헤더에 charset이 없는 매체가 있다 (2026-10-01, stoo.com·셀럽미디어)."""
    html = (
        "<html><head><meta charset='euc-kr'></head>"
        "<body><div id='article'>A아티스트이 신곡을 공개했다.</div></body></html>"
    ).encode("euc-kr")

    class Response:
        content = html
        text = html.decode("utf-8", "replace")   # httpx가 잘못 읽은 모습

        def raise_for_status(self):
            pass

    body = fetch_article_body(
        "http://news.example/euckr", keyword="A아티스트", http_get=lambda *_a, **_k: Response()
    )

    assert body is not None
    assert "A아티스트이 신곡을 공개했다." in body


def test_fetch_article_body_retries_when_the_server_drops_the_response():
    """stoo.com 은 같은 URL 을 1차에서 끊고 2차에서 내준다 (2026-12-18)."""
    import httpx

    html = "<html><body><div id='article'>A아티스트이 신곡을 공개했다.</div></body></html>"
    calls = []

    def flaky_get(*_args, **_kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.RemoteProtocolError("Server disconnected without sending a response.")
        return FakeResponse(text=html)

    body = fetch_article_body("http://www.stoo.com/article.php?aid=1", http_get=flaky_get)

    assert body == "A아티스트이 신곡을 공개했다."
    assert len(calls) == 2


def test_fetch_article_body_does_not_retry_a_status_code():
    """404·403 은 다시 물어도 그대로다. 삭제된 기사에 세 번씩 가지 않는다."""
    import httpx

    calls = []

    class NotFound:
        content = b""
        text = ""

        def raise_for_status(self):
            raise httpx.HTTPStatusError("404", request=None, response=None)

    def not_found_get(*_args, **_kwargs):
        calls.append(1)
        return NotFound()

    assert fetch_article_body("http://news.example/gone", http_get=not_found_get) is None
    assert len(calls) == 1
