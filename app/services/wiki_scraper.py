import hashlib
import re
from dataclasses import dataclass, field
from urllib.parse import unquote, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup, Tag

from app.services.wiki_content import strip_site_boilerplate


class WikiFetchError(RuntimeError):
    pass


@dataclass(frozen=True)
class DetailLink:
    title: str
    url: str


@dataclass
class ScrapedDocument:
    title: str
    sections: dict[str, str]
    normalized_content: str
    content_hash: str
    detail_links: list[DetailLink] = field(default_factory=list)


BODY_TAGS = ("p", "li", "td", "blockquote")
PARAGRAPH_CLASS = "wiki-paragraph"


def _is_paragraph_div(node: Tag) -> bool:
    return node.name == "div" and PARAGRAPH_CLASS in (node.get("class") or [])


def _is_body_block(node: Tag) -> bool:
    """본문 블록이면서 상위 블록에 중복 포함되지 않는 노드인지 판단한다.

    나무위키 서술 본문은 `div.wiki-paragraph`에 들어 있어서 표준 본문 태그만
    보면 표가 아닌 문서는 대부분을 놓친다.
    """
    if not (node.name in BODY_TAGS or _is_paragraph_div(node)):
        return False
    for parent in node.parents:
        if isinstance(parent, Tag) and (
            parent.name in BODY_TAGS or _is_paragraph_div(parent)
        ):
            return False
    return True


def normalize_text(text: str) -> str:
    text = text.replace("\u200b", "").replace("\xa0", " ")
    text = re.sub(r"\[\d+\]", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def parse_wiki_html(html: str, source_url: str | None = None) -> ScrapedDocument:
    """정제된 문단 스냅샷과 명시적 상세 문서 링크를 만든다.

    일반 탐색 링크가 문서 그래프를 무제한 확장하지 않도록 `자세한 내용` 또는
    `상세 내용` 문맥의 동일 호스트 `/w/` 링크만 보존한다.
    """
    soup = BeautifulSoup(html, "html.parser")
    title_node = soup.find("h1")
    title = normalize_text(title_node.get_text(" ", strip=True)) if title_node else "문서"

    root = soup.find("article") or soup.find("main") or soup.body
    if root is None:
        raise WikiFetchError("문서 본문을 찾을 수 없습니다.")

    for node in root.select(
        "script, style, nav, footer, aside, form, button, noscript, "
        "[aria-hidden='true'], .toc, .wiki-toc"
    ):
        node.decompose()

    detail_links: list[DetailLink] = []
    seen_urls: set[str] = set()
    if source_url:
        source_host = urlparse(source_url).netloc
        for anchor in root.select("a[href]"):
            parent = anchor.find_parent(["p", "li", "td", "blockquote"]) or anchor.parent
            context = normalize_text(parent.get_text(" ", strip=True)) if parent else ""
            if "참고" not in context or not any(
                phrase in context for phrase in ("자세한 내용", "상세 내용")
            ):
                continue
            absolute_url = urljoin(source_url, anchor.get("href", ""))
            parsed_link = urlparse(absolute_url)
            if parsed_link.netloc != source_host or not parsed_link.path.startswith("/w/"):
                continue
            normalized_url = parsed_link._replace(fragment="").geturl()
            if normalized_url in seen_urls:
                continue
            seen_urls.add(normalized_url)
            detail_links.append(
                DetailLink(
                    title=normalize_text(unquote(parsed_link.path.removeprefix("/w/"))),
                    url=normalized_url,
                )
            )

    sections: dict[str, str] = {}
    current_heading = "개요"
    parts: list[str] = []

    def flush() -> None:
        nonlocal parts
        text = normalize_text("\n".join(parts))
        if text:
            if current_heading in sections:
                sections[current_heading] += "\n" + text
            else:
                sections[current_heading] = text
        parts = []

    for node in root.descendants:
        if not isinstance(node, Tag):
            continue
        if node.name in {"h2", "h3", "h4"}:
            flush()
            current_heading = normalize_text(node.get_text(" ", strip=True)) or "제목 없음"
        elif _is_body_block(node):
            value = normalize_text(node.get_text(" ", strip=True))
            cleaned = strip_site_boilerplate(value)
            if cleaned:
                # 사이트 공통 문구는 문서 끝이 아니라 중간에도 나온다. 해당 블록만
                # 버리고 탐색은 계속해야 뒤에 오는 실제 본문을 잃지 않는다.
                parts.append(cleaned)
    flush()

    if not sections:
        text = normalize_text(root.get_text("\n", strip=True))
        if not text:
            raise WikiFetchError("정제 후 저장할 본문이 없습니다.")
        sections = {"본문": text}

    normalized_content = "\n\n".join(
        f"## {heading}\n{body}" for heading, body in sections.items()
    )
    content_hash = hashlib.sha256(normalized_content.encode("utf-8")).hexdigest()
    return ScrapedDocument(
        title,
        sections,
        normalized_content,
        content_hash,
        detail_links,
    )


def _rule_matcher(pattern: str) -> re.Pattern[str]:
    """robots.txt 경로 규칙을 정규식으로 바꾼다.

    `*`는 임의 문자열, 끝의 `$`는 완전 일치를 뜻한다.
    """
    anchored = pattern.endswith("$")
    body = pattern[:-1] if anchored else pattern
    expression = "".join(".*" if char == "*" else re.escape(char) for char in body)
    return re.compile(f"^{expression}$" if anchored else f"^{expression}")


def _agent_rules(robots_text: str, user_agent: str) -> list[tuple[str, bool]]:
    """user-agent에 적용되는 `(경로 규칙, 허용 여부)` 목록을 뽑는다.

    `User-agent`가 다시 나오면 새 그룹으로 보고, 이름이 더 구체적으로 일치하는
    그룹을 우선한다. 일치하는 그룹이 없으면 `*` 그룹을 쓴다.
    """
    groups: list[tuple[list[str], list[tuple[str, bool]]]] = []
    agents: list[str] = []
    rules: list[tuple[str, bool]] = []

    for raw_line in robots_text.splitlines():
        field, separator, value = raw_line.split("#", 1)[0].partition(":")
        if not separator:
            continue
        field = field.strip().lower()
        value = value.strip()
        if field == "user-agent":
            if rules:
                groups.append((agents, rules))
                agents = []
                rules = []
            agents.append(value.lower())
        elif field in {"allow", "disallow"} and agents and value:
            # 값이 빈 Disallow는 제한이 없다는 뜻이므로 규칙으로 저장하지 않는다.
            rules.append((value, field == "allow"))
    if agents:
        groups.append((agents, rules))

    target = user_agent.lower()
    selected: list[tuple[str, bool]] = []
    best_score = -1
    for group_agents, group_rules in groups:
        for agent in group_agents:
            score = 0 if agent == "*" else (len(agent) if agent in target else -1)
            if score > best_score:
                best_score = score
                selected = group_rules
    return selected


def _path_allowed(rules: list[tuple[str, bool]], url: str) -> bool:
    """가장 길게 일치하는 규칙을 따른다. 길이가 같으면 Allow가 이긴다.

    표준 라이브러리 `RobotFileParser`는 첫 일치에서 멈추기 때문에
    `Disallow: /` 다음에 `Allow: /w/`를 두는 사이트를 전부 금지로 읽는다.
    """
    parsed = urlparse(url)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"

    decision = True
    matched_length = -1
    for pattern, allowed in rules:
        if not _rule_matcher(pattern).match(path):
            continue
        if len(pattern) > matched_length or (len(pattern) == matched_length and allowed):
            matched_length = len(pattern)
            decision = allowed
    return decision


def _robots_allowed(url: str, user_agent: str, timeout: int) -> bool:
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            response = client.get(robots_url, headers={"User-Agent": user_agent})
        if response.status_code >= 400:
            return False
        return _path_allowed(_agent_rules(response.text, user_agent), url)
    except httpx.HTTPError as exc:
        raise WikiFetchError(f"robots.txt 확인 실패: {exc}") from exc


def fetch_wiki_document(
    url: str,
    user_agent: str,
    timeout: int,
    respect_robots: bool = True,
) -> ScrapedDocument:
    if respect_robots and not _robots_allowed(url, user_agent, timeout):
        raise WikiFetchError("robots.txt 정책에서 이 문서의 자동 수집을 허용하지 않습니다.")
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            response = client.get(
                url,
                headers={
                    "User-Agent": user_agent,
                    "Accept-Language": "ko-KR,ko;q=0.9",
                },
            )
            response.raise_for_status()
    except httpx.HTTPError as exc:
        raise WikiFetchError(f"문서 요청 실패: {exc}") from exc
    return parse_wiki_html(response.text, source_url=url)
