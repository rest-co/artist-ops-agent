import json
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.models import NewsArticle
from app.services.news_rag_service import search_news_chunks


NOT_FOUND_ANSWER = "현재 저장된 뉴스에서는 해당 내용을 찾지 못했습니다."


@dataclass(frozen=True)
class DateRange:
    start: date | None = None
    end: date | None = None


RELATIVE_DAYS = {"오늘": 0, "어제": 1, "그제": 2, "그저께": 2, "엊그제": 2}


def _infer_year(month: int, day: int, today: date) -> int:
    """연도를 안 쓴 날짜의 연도를 고른다.

    사람은 보통 `8월 19일`처럼 연도를 빼고 말한다. 올해로 보되, 그러면 미래가
    되는 경우(1월에 `12월 30일`을 묻는 경우)에는 작년으로 본다. 수집한 기사는
    항상 과거이기 때문이다.
    """
    try:
        candidate = date(today.year, month, day)
    except ValueError:
        return today.year
    return today.year if candidate <= today else today.year - 1


def extract_date_range(question: str, *, today: date | None = None) -> DateRange:
    """질문에서 날짜를 뽑아 DB 필터용 반열린 범위로 바꾼다.

    끝을 하루 뒤로 두는 것은 `그날 00:00 이상 다음날 00:00 미만`으로 거르기
    위해서다. 수집 범위를 정하는 방식과 같다.
    """
    today = today or date.today()
    normalized = question.replace(".", "-").replace("/", "-")
    range_match = re.search(
        r"(20\d{2})-(\d{1,2})-(\d{1,2})\s*(?:부터|~|에서)\s*"
        r"(20\d{2})-(\d{1,2})-(\d{1,2})",
        normalized,
    )
    if range_match:
        start = date(*map(int, range_match.groups()[:3]))
        end = date(*map(int, range_match.groups()[3:])) + timedelta(days=1)
        return DateRange(start, end)

    day_match = re.search(r"(20\d{2})년\s*(\d{1,2})월\s*(\d{1,2})일", question)
    if not day_match:
        day_match = re.search(r"(20\d{2})-(\d{1,2})-(\d{1,2})", normalized)
    if day_match:
        target = date(*map(int, day_match.groups()))
        return DateRange(target, target + timedelta(days=1))

    for word, delta in RELATIVE_DAYS.items():
        if word in question:
            target = today - timedelta(days=delta)
            return DateRange(target, target + timedelta(days=1))

    # `최근 3일`을 먼저 본다. 아래의 맨날짜 규칙이 `3일`을 날짜로 집어가면 안 된다.
    recent_match = re.search(r"최근\s*(\d+)일", question)
    if recent_match:
        days = int(recent_match.group(1))
        return DateRange(today - timedelta(days=days - 1), today + timedelta(days=1))

    bare_day = re.search(r"(?<!\d)(\d{1,2})월\s*(\d{1,2})일", question)
    if bare_day:
        month, day = map(int, bare_day.groups())
        try:
            target = date(_infer_year(month, day, today), month, day)
        except ValueError:
            return DateRange()
        return DateRange(target, target + timedelta(days=1))

    month_match = re.search(r"(20\d{2})년\s*(\d{1,2})월", question)
    if month_match:
        year, month = map(int, month_match.groups())
    else:
        bare_month = re.search(r"(?<!\d)(\d{1,2})월(?!\s*\d)", question)
        if not bare_month:
            return DateRange()
        month = int(bare_month.group(1))
        year = _infer_year(month, 1, today)
    if not 1 <= month <= 12:
        return DateRange()
    start = date(year, month, 1)
    end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    return DateRange(start, end)


def merge_chunk_matches(matches: list[dict]) -> list[dict]:
    """한 기사의 여러 vector chunk를 하나의 결과로 합친다."""
    grouped: dict[int, dict] = {}
    for match in matches:
        metadata = match["metadata"]
        article_id = int(metadata["article_id"])
        item = grouped.setdefault(
            article_id,
            {"article_id": article_id, "matched_chunks": [], "distance": match.get("distance")},
        )
        if metadata["chunk_index"] not in item["matched_chunks"]:
            item["matched_chunks"].append(metadata["chunk_index"])
        distance = match.get("distance")
        if distance is not None and (item["distance"] is None or distance < item["distance"]):
            item["distance"] = distance
    for item in grouped.values():
        item["matched_chunks"].sort()
    return sorted(grouped.values(), key=lambda item: (item["distance"] is None, item["distance"]))


def get_group_articles(db: Session, group_ids: list[int]) -> list[NewsArticle]:
    """대표 기사와 같은 대표 ID를 갖는 하위 기사를 발행일·ID 오름차순으로 반환한다."""
    if not group_ids:
        return []
    return list(
        db.scalars(
            select(NewsArticle)
            .where(
                or_(
                    NewsArticle.id.in_(group_ids),
                    NewsArticle.representative_article_id.in_(group_ids),
                )
            )
            .order_by(NewsArticle.published_at, NewsArticle.id)
        )
    )


def _article_payload(article: NewsArticle, matched_chunks: list[int] | None = None) -> dict:
    payload = {
        "article_id": article.id,
        "news_group_id": article.representative_article_id or article.id,
        "title": article.title,
        "pub_date": article.published_at.isoformat(),
        "link": article.original_link or article.link,
        "summary": article.summary or article.description or (article.body or "")[:500],
    }
    if matched_chunks is not None:
        payload["matched_chunks"] = matched_chunks
    return payload


def _wants_group_articles(question: str) -> bool:
    markers = ("같은 뉴스", "같은 내용", "관련 기사 전체", "관련 기사도", "모두 알려")
    return any(marker in question for marker in markers)


def _wants_latest_news(question: str) -> bool:
    markers = ("최신 뉴스", "최신 소식", "가장 최근", "가장 마지막", "최근 뉴스", "최근 소식", "마지막 뉴스")
    return any(marker in question for marker in markers)


def _concert_schedule_answer(question: str, articles: list[dict]) -> str | None:
    """콘서트 일정 질문은 검색된 근거 문장의 날짜·장소를 그대로 반환한다."""
    if "콘서트" not in question or not re.search(r"일정|언제|날짜|개최", question):
        return None
    for article in articles:
        for line in article["summary"].splitlines():
            sentence = line.strip().lstrip("- ").strip()
            if "콘서트" in sentence and re.search(r"\d{1,2}월\s*\d{1,2}일", sentence):
                return sentence
    return None


def _parse_llm_answer(payload: dict) -> str:
    """Ollama가 JSON 강제를 따르지 않아도 유효한 텍스트 답변을 보존한다."""
    raw = str(payload.get("message", {}).get("content", "")).strip()
    if not raw:
        return "검색된 기사 기준으로 정리했습니다."
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", raw, flags=re.DOTALL | re.IGNORECASE)
    candidate = fenced.group(1).strip() if fenced else raw
    try:
        parsed = json.loads(candidate)
        answer = str(parsed.get("answer", "")).strip()
        return answer or "검색된 기사 기준으로 정리했습니다."
    except (TypeError, ValueError, json.JSONDecodeError):
        return candidate


def _grounded_answer(question: str, articles: list[dict], chat_client) -> str:
    generation_articles = articles[:3]
    sources = "\n\n".join(
        f"[{index}] 제목: {article['title']}\n"
        f"발행일: {article['pub_date']}\n"
        f"핵심 내용: {article['summary'][:700]}\n"
        f"링크: {article['link']}"
        for index, article in enumerate(generation_articles, start=1)
    )
    messages = [
        {
            "role": "system",
            "content": (
                "제공된 뉴스 검색 결과만 사용해 한국어로 답하세요. 추측하거나 일반 지식으로 "
                "보충하지 마세요. 같은 기사의 여러 chunk를 별도 기사로 말하지 마세요. "
                "JSON 객체 하나만 반환하세요: answer(문자열)."
            ),
        },
        {"role": "user", "content": f"질문: {question}\n\n검색 결과:\n{sources}"},
    ]
    try:
        payload = chat_client(messages)
        answer = _parse_llm_answer(payload)
    except RuntimeError:
        raise
    except (KeyError, TypeError, ValueError):
        answer = "검색된 기사 기준으로 정리했습니다."
    return answer


def _answer_from_articles(
    db: Session, question: str, articles: list[dict], chat_client, include_group_articles: bool
) -> dict:
    """찾은 기사로 답을 만든다. 최신 기사 경로와 검색 경로가 같이 쓴다."""
    if not articles:
        return {"answer": NOT_FOUND_ANSWER, "articles": [], "group_articles": []}
    group_articles = []
    if include_group_articles or _wants_group_articles(question):
        group_ids = [article["news_group_id"] for article in articles]
        group_articles = [_article_payload(article) for article in get_group_articles(db, group_ids)]
    return {
        "answer": _concert_schedule_answer(question, articles)
        or _grounded_answer(question, articles, chat_client),
        "articles": articles,
        "group_articles": group_articles,
    }


def answer_news_question(
    db: Session,
    question: str,
    *,
    query_embedder,
    chat_client,
    embedding_model: str,
    top_k: int = 10,
    include_group_articles: bool = False,
) -> dict:
    """vector 후보를 DB 원본 기사로 복원하고, 근거에만 기반한 답변을 생성한다."""
    date_range = extract_date_range(question)
    if _wants_latest_news(question) and not date_range.start:
        latest_rows = db.scalars(
            select(NewsArticle)
            .order_by(NewsArticle.published_at.desc(), NewsArticle.id.desc())
            .limit(top_k)
        ).all()
        latest_rows = [
            article
            for article in latest_rows
            if "관련 내용 없음" not in (article.summary or "")
        ]
        articles = [_article_payload(article) for article in latest_rows]
        return _answer_from_articles(db, question, articles, chat_client, include_group_articles)

    window_start = window_end = None
    if date_range.start and date_range.end:
        window_start = datetime.combine(date_range.start, time.min)
        window_end = datetime.combine(date_range.end, time.min)
    matches = search_news_chunks(
        db,
        query_embedder(question),
        model=embedding_model,
        limit=top_k * 3,
        start=window_start,
        end=window_end,
    )
    if not matches:
        return {"answer": NOT_FOUND_ANSWER, "articles": [], "group_articles": []}

    merged = merge_chunk_matches(matches)[:top_k]
    article_ids = [item["article_id"] for item in merged]
    filters = [NewsArticle.id.in_(article_ids)]
    if date_range.start and date_range.end:
        filters.append(
            and_(
                NewsArticle.published_at >= datetime.combine(date_range.start, time.min),
                NewsArticle.published_at < datetime.combine(date_range.end, time.min),
            )
        )
    found_by_id = {
        article.id: article
        for article in db.scalars(select(NewsArticle).where(*filters)).all()
    }
    articles = [
        _article_payload(found_by_id[item["article_id"]], item["matched_chunks"])
        for item in merged
        if item["article_id"] in found_by_id
    ]
    return _answer_from_articles(db, question, articles, chat_client, include_group_articles)
