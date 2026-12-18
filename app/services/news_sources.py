import logging
import re
from collections.abc import Callable
from datetime import datetime
from html import unescape

import httpx
from bs4 import BeautifulSoup

from app.services.ollama import chat
from app.services.news_service import NewsCandidate


logger = logging.getLogger(__name__)

NAVER_NEWS_API_URL = "https://openapi.naver.com/v1/search/news.json"
ARTICLE_SELECTORS = (
    "._article_content",
    "#article-view-content-div",
    "#article_txt",
    "#subCtsMain",
    "#news_body_area",
    ".read_body",
    ".col-12",
    "#articleContent",
    "#articleBody",
    ".gmv2c_con01.detailCont",
    ".articleBody",
    ".viewConts",
    ".view_contents",
    ".view_news",
    ".main-news-article",
    ".newsCont",
    ".content_left_wrap",
    ".fr-view",
    "#article",
    "#content",
    ".news_con",
    # tbs.seoul.kr 은 본문을 ul > li 에 담는다. div 만 보면 안 걸린다.
    ".sub2-text1",
    ".contents",
    ".content",
)
FALLBACK_SELECTORS = ("article", "main", "[itemprop='articleBody']", ".content")
# stoo.com 이 응답 도중 연결을 끊는 빈도가 1/5 쯤이라 전송 오류만 다시 시도한다.
FETCH_ATTEMPTS = 3


def _clean_html_text(value: str) -> str:
    return unescape(re.sub(r"<[^>]+>", "", value or "")).strip()


def search_naver_news(
    keyword: str,
    start_at: datetime,
    end_at: datetime,
    *,
    client_id: str,
    client_secret: str,
    http_get: Callable = httpx.get,
) -> list[NewsCandidate]:
    """네이버 최신순 결과에서 KST 반개구간에 속한 기사만 반환한다."""
    if not client_id or not client_secret:
        raise RuntimeError("네이버 뉴스 API 자격 증명이 설정되지 않았습니다.")

    headers = {
        "X-Naver-Client-Id": client_id,
        "X-Naver-Client-Secret": client_secret,
    }
    candidates: list[NewsCandidate] = []
    start = 1
    while start <= 1000:
        response = http_get(
            NAVER_NEWS_API_URL,
            headers=headers,
            params={"query": keyword, "display": 100, "start": start, "sort": "date"},
            timeout=10,
        )
        response.raise_for_status()
        items = response.json().get("items", [])
        if not items:
            break

        reached_older_item = False
        for item in items:
            try:
                published_at = datetime.strptime(
                    item.get("pubDate", ""), "%a, %d %b %Y %H:%M:%S %z"
                )
            except ValueError:
                continue
            if start_at <= published_at < end_at:
                candidates.append(
                    NewsCandidate(
                        title=_clean_html_text(item.get("title", "")),
                        description=_clean_html_text(item.get("description", "")),
                        link=item.get("link", ""),
                        original_link=item.get("originallink") or None,
                        published_at=published_at,
                    )
                )
            if published_at < start_at:
                reached_older_item = True
                break
        if reached_older_item:
            break
        start += 100
    return candidates


def fetch_article_body(
    url: str,
    *,
    keyword: str | None = None,
    http_get: Callable = httpx.get,
) -> str | None:
    # 언론사 한 곳이 연결을 끊으면 그 기사만 포기한다. 예전에는 이 예외가 수집
    # 전체를 죽여서, 316건짜리 날에는 한 번 돌릴 때마다 한 건씩만 전진했다
    # (2026-10-01, stoo.com). 같은 날짜 창을 다시 모으면 본문 빈 기사를 다시
    # 받지만(`news_service`), 정기 수집은 어제치만 모으므로 지난 날짜는 다시
    # 오지 않는다.
    #
    # stoo.com 은 다섯 번에 한 번꼴로 응답 도중 연결을 끊는다. 같은 URL 이 1차
    # 시도에서 RemoteProtocolError, 2차에서 200 이다. 그래서 전송 오류만 세 번
    # 시도한다. 404·403 같은 상태 코드는 다시 물어도 그대로라 재시도하지 않는다.
    for attempt in range(FETCH_ATTEMPTS):
        try:
            response = http_get(
                url,
                headers={"User-Agent": "ArtistOpsMonitor/0.2"},
                timeout=10,
                follow_redirects=True,
            )
            response.raise_for_status()
            break
        except httpx.TransportError as exc:
            if attempt + 1 < FETCH_ATTEMPTS:
                logger.info(
                    "기사 본문 전송이 끊겨 다시 시도합니다(%d/%d): %s (%s)",
                    attempt + 1,
                    FETCH_ATTEMPTS,
                    url,
                    exc,
                )
                continue
            logger.warning("기사 본문을 가져오지 못해 건너뜁니다: %s (%s)", url, exc)
            return None
        except httpx.HTTPError as exc:
            logger.warning("기사 본문을 가져오지 못해 건너뜁니다: %s (%s)", url, exc)
            return None
    # 바이트를 그대로 넘긴다. stoo.com·셀럽미디어처럼 EUC-KR인데 응답 헤더에
    # charset이 없는 매체가 있고, 그때 httpx는 UTF-8로 읽어 글자가 깨진다. 깨진
    # 본문은 아래 키워드 검사를 통과하지 못해 본문 없음으로 버려졌다(진단 당시 48건).
    # BeautifulSoup은 바이트를 받으면 meta charset을 보고 해독한다.
    soup = BeautifulSoup(response.content, "html.parser")
    for selector in ARTICLE_SELECTORS:
        article = soup.select_one(selector)
        if article is None:
            continue
        text = article.get_text("\n", strip=True)
        if text and (not keyword or keyword in text):
            return text

    candidates = [
        article
        for selector in FALLBACK_SELECTORS
        for article in soup.select(selector)
        if article.get_text(" ", strip=True)
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda article: len(article.get_text(" ", strip=True))).get_text(
        "\n", strip=True
    )


def summarize_news_article(
    body: str,
    *,
    keyword: str,
    base_url: str,
    model: str,
    chatter: Callable = chat,
    provider: str = "ollama",
) -> str:
    options = {"timeout": 300}
    if provider != "ollama":
        options["provider"] = provider
    response = chatter(
        base_url,
        model,
        [
            {
                "role": "system",
                "content": (
                    "너는 뉴스 모니터링 분석가다. 기사에 적힌 사실만 사용하고 "
                    "추론이나 전망을 추가하지 않는다. 기사 제목과 도입부의 중심 사건을 "
                    "후반 배경정보보다 우선한다. 반드시 다음 세 섹션과 순서를 그대로 사용한다.\n\n"
                    "1. 기사 핵심 이슈\n"
                    "기사의 중심 사건을 1~2문장으로 설명한다.\n\n"
                    f"2. 기사에서 확인된 {keyword} 언급\n"
                    "기사 처음부터 끝까지 검토하고 명시적으로 확인되는 관련 사실을 "
                    "5~8개 불릿 목록으로 작성한다. 굿즈·팬클럽뿐 아니라 "
                    "앨범·음원·뮤직비디오·공연·일정 "
                    "등 서로 다른 최신 운영 주제를 빠뜨리지 않는다. 과거 경력은 최신 활동보다 "
                    "우선하지 않으며 과거 경력·과거 대표곡은 생략한다. "
                    "농담·비유·홍보 표현을 실제 기능이나 검증된 사실처럼 "
                    "단정하지 않는다. 인용문에 마사지·귀신 퇴치·클럽 모드 같은 비현실적 "
                    "기능이 나열되면 유머성 홍보 표현임을 명시한다.\n\n"
                    f"3. {keyword} 관점 핵심 요약\n"
                    "앞의 사실만 종합해 1~2문장으로 요약한다."
                ),
            },
            {
                "role": "user",
                "content": f"키워드: {keyword}\n\n기사 본문:\n{body[:12000]}",
            },
        ],
        **options,
    )
    return response["message"]["content"].strip()
