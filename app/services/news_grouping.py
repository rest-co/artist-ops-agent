import json
import re
from collections.abc import Callable, Sequence

from app.models import NewsArticle


class NewsGroupingError(RuntimeError):
    pass


GROUPING_SYSTEM_PROMPT = (
    "너는 뉴스 편집자다. 대표 기사와 후보 기사 목록을 보고 대표 기사와 같은 사건을 "
    "다루는 후보만 고른다. 같은 인물이 등장한다는 이유만으로 묶지 않는다. "
    "행사명·작품명·사건명이 같아야 같은 이슈다. 확실하지 않으면 고르지 않는다. "
    '반드시 JSON만 반환한다: {"same_issue_ids": [정수 배열]}'
)


STOP_TOKENS = frozenset(
    {
        "a아티스트",  # text.lower() 뒤에 비교하므로 소문자로 둔다
        "주우재",
        "공식",
        "단독",
        "합류",
        "출연",
        "새",
        "신규",
        "대표단",
        "확정",
        "이달",
        "시즌",
        "소식",
        "관련",
        "기사",
        "가수",
        "배우",
        "함께",
        "한다",
        "힘입어",
    }
)
NAME_PREFIXES = ("a아티스트", "주우재")
ALIASES = {
    "우발라2": "우리들의 발라드2",
    "우리들의발라드2": "우리들의 발라드2",
}


PARTICLE_SUFFIXES = ("에는", "에서", "으로", "에게", "은", "는", "이", "가", "을", "를", "과", "와", "의", "에")


def _strip_particle(token: str) -> str:
    for suffix in PARTICLE_SUFFIXES:
        if len(token) > len(suffix) + 2 and token.endswith(suffix):
            return token[: -len(suffix)]
    return token


def _topic_tokens(article: NewsArticle) -> set[str]:
    text = f"{article.title} {article.description}".lower()
    for source, replacement in ALIASES.items():
        text = text.replace(source, replacement)
    return {
        _strip_particle(token)
        for token in re.findall(r"[가-힣a-z0-9]+", text)
        if len(_strip_particle(token)) >= 2
        and not _strip_particle(token).isdigit()
        and _strip_particle(token) not in STOP_TOKENS
        and not _strip_particle(token).startswith(NAME_PREFIXES)
    }


GENERIC_TOPIC_TOKENS = frozenset(
    {"공연", "콘서트", "페스티벌", "프로그램", "방송", "비하인드", "무대", "음악"}
)


def _is_related(left: NewsArticle, right: NewsArticle) -> bool:
    common_tokens = _topic_tokens(left) & _topic_tokens(right)
    distinctive_tokens = common_tokens - GENERIC_TOPIC_TOKENS
    return any(len(token) >= 4 for token in distinctive_tokens)


def group_news_articles(articles: Sequence[NewsArticle]) -> list[list[NewsArticle]]:
    """입력 순서를 보존하며 동일 실행의 유사 기사를 그룹으로 묶는다."""
    groups: list[list[NewsArticle]] = []
    for article in articles:
        for group in groups:
            if any(_is_related(article, member) for member in group):
                group.append(article)
                break
        else:
            groups.append([article])
    return groups


def _article_brief(article: NewsArticle) -> str:
    summary = (article.summary or article.description or "").strip()[:300]
    return f"id={article.id} | 제목: {article.title} | 요약: {summary}"


def _same_issue_ids(
    representative: NewsArticle,
    batch: Sequence[NewsArticle],
    chat_client: Callable[[list[dict]], dict],
) -> set[int]:
    """LLM이 고른 후보 ID를 검증해서 돌려준다.

    넘기지 않은 ID가 섞여 오면 결과 전체를 신뢰할 수 없다고 보고 예외를 낸다.
    """
    allowed = {article.id for article in batch}
    candidates = "\n".join(_article_brief(article) for article in batch)
    messages = [
        {"role": "system", "content": GROUPING_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"대표 기사:\n{_article_brief(representative)}\n\n"
                f"후보 기사:\n{candidates}"
            ),
        },
    ]
    try:
        payload = chat_client(messages)
        result = json.loads(payload["message"]["content"])
        raw_ids = result["same_issue_ids"]
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise NewsGroupingError(f"LLM 그룹화 응답을 해석하지 못했습니다: {exc}") from exc
    if not isinstance(raw_ids, list):
        raise NewsGroupingError("same_issue_ids가 배열이 아닙니다.")

    chosen: set[int] = set()
    for raw_id in raw_ids:
        if isinstance(raw_id, bool) or not isinstance(raw_id, int):
            raise NewsGroupingError(f"기사 ID가 정수가 아닙니다: {raw_id!r}")
        if raw_id not in allowed:
            raise NewsGroupingError(f"넘기지 않은 기사 ID가 반환됐습니다: {raw_id}")
        chosen.add(raw_id)
    return chosen


def group_news_articles_by_llm(
    articles: Sequence[NewsArticle],
    *,
    chat_client: Callable[[list[dict]], dict],
    batch_size: int = 10,
) -> list[list[NewsArticle]]:
    """대표 기사마다 남은 후보를 배치로 비교해 같은 이슈끼리 묶는다.

    후보를 한 번에 다 넘기면 입력이 길어지면서 분류가 흔들리므로 배치로 나눈다.
    """
    remaining = list(articles)
    groups: list[list[NewsArticle]] = []
    while remaining:
        representative = remaining.pop(0)
        chosen: set[int] = set()
        for start in range(0, len(remaining), batch_size):
            batch = remaining[start : start + batch_size]
            chosen |= _same_issue_ids(representative, batch, chat_client)
        groups.append(
            [representative, *(item for item in remaining if item.id in chosen)]
        )
        remaining = [item for item in remaining if item.id not in chosen]
    return groups


def assign_representative_articles(
    articles: Sequence[NewsArticle],
    *,
    grouper: Callable[[Sequence[NewsArticle]], list[list[NewsArticle]]] = group_news_articles,
) -> list[list[NewsArticle]]:
    """각 그룹의 첫 기사를 대표로 두고 나머지를 대표 기사에 연결한다."""
    groups = grouper(articles)
    for group in groups:
        representative = group[0]
        representative.representative_article_id = None
        for article in group[1:]:
            article.representative_article_id = representative.id
    return groups
