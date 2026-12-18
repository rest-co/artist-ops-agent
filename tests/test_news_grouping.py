import json
from datetime import datetime

import pytest

from app.models import NewsArticle
from app.services.news_grouping import (
    NewsGroupingError,
    assign_representative_articles,
    group_news_articles,
    group_news_articles_by_llm,
)


def _reply(ids: list) -> dict:
    return {"message": {"content": json.dumps({"same_issue_ids": ids})}}


def article(article_id: int, title: str, description: str = "") -> NewsArticle:
    return NewsArticle(
        id=article_id,
        run_id=1,
        title=title,
        description=description,
        link=f"https://news.example/{article_id}",
        published_at=datetime(2026, 8, 4, 12, article_id),
    )


def test_group_news_articles_groups_same_program_and_keeps_unrelated_article_separate():
    latest = article(
        1,
        "주우재·A아티스트, 우리들의 발라드2 합류",
        "A아티스트과 주우재가 탑백귀 대표단으로 합류한다.",
    )
    related = article(
        2,
        "주우재XA아티스트, 우발라2 새 탑백귀 대표단 확정",
        "우리들의 발라드2 새 시즌 대표단 합류 소식이다.",
    )
    unrelated = article(
        3,
        "임영웅, 산골총각 영웅 마지막회 계란말이 도전",
        "A아티스트은 과거 게스트 명단에만 언급됐다.",
    )

    groups = group_news_articles([latest, related, unrelated])

    assert [[item.id for item in group] for group in groups] == [[1, 2], [3]]


def test_group_news_articles_groups_same_event_when_roundup_only_uses_event_name():
    event = article(
        1,
        "KB 뮤직파크 페스티벌 2026 개최",
        "A아티스트이 둘째 날 무대에 오른다.",
    )
    roundup = article(
        2,
        "은행권 금융 브리핑",
        "여러 금융사 소식과 뮤직파크 출연진을 함께 소개했다.",
    )

    groups = group_news_articles([event, roundup])

    assert [[item.id for item in group] for group in groups] == [[1, 2]]


def test_group_news_articles_keeps_different_events_separate_when_only_generic_words_overlap():
    festival = article(
        1,
        "A아티스트 가을 페스티벌 공연",
        "음악 페스티벌 무대 출연 소식",
    )
    concert = article(
        2,
        "A아티스트 겨울 페스티벌 공연",
        "별도 페스티벌 무대 예매 소식",
    )

    groups = group_news_articles([festival, concert])

    assert [[item.id for item in group] for group in groups] == [[1], [2]]


def test_group_news_articles_does_not_group_articles_that_only_share_artist_mention():
    ballad = article(
        1,
        "주우재·A아티스트, 우리들의 발라드2 합류",
        "가수 A아티스트이 탑백귀 대표단으로 함께한다.",
    )
    hero = article(
        2,
        "가수 임영웅, 산골총각 영웅 마지막회 계란말이 도전",
        "가수 A아티스트이 매회 게스트 명단에 함께 한다.",
    )

    groups = group_news_articles([ballad, hero])

    assert [[item.id for item in group] for group in groups] == [[1], [2]]


def test_group_news_articles_does_not_group_articles_that_only_share_inflected_person_name():
    first = article(1, "임영웅은 새 앨범 준비", "A아티스트도 언급됐다.")
    second = article(2, "임영웅은 해외 일정", "A아티스트과 무관한 별도 소식이다.")

    groups = group_news_articles([first, second])

    assert [[item.id for item in group] for group in groups] == [[1], [2]]


def test_assign_representative_articles_links_related_articles_to_first_article():
    representative = article(1, "A아티스트, 우리들의 발라드2 합류")
    related = article(2, "A아티스트, 우발라2 탑백귀 대표단 합류")
    unrelated = article(3, "임영웅, 산골총각 영웅 마지막회")

    groups = assign_representative_articles([representative, related, unrelated])

    assert [[item.id for item in group] for group in groups] == [[1, 2], [3]]
    assert representative.representative_article_id is None
    assert related.representative_article_id == 1
    assert unrelated.representative_article_id is None


def test_group_news_articles_by_llm_groups_selected_candidates():
    representative = article(1, "A아티스트 콘서트 개최")
    related = article(2, "A아티스트 단독 공연 소식")
    unrelated = article(3, "A아티스트 신곡 발매")

    def chat_client(messages):
        return _reply([2])

    groups = group_news_articles_by_llm(
        [representative, related, unrelated], chat_client=chat_client
    )

    assert [[item.id for item in group] for group in groups] == [[1, 2], [3]]


def test_group_news_articles_by_llm_splits_candidates_into_batches():
    articles = [article(index, f"기사 {index}") for index in range(1, 14)]
    batch_sizes = []

    def chat_client(messages):
        candidates = messages[1]["content"].split("후보 기사:")[1].strip().splitlines()
        batch_sizes.append(len(candidates))
        return _reply([])

    group_news_articles_by_llm(articles, chat_client=chat_client, batch_size=10)

    assert batch_sizes[:2] == [10, 2]


def test_group_news_articles_by_llm_rejects_unknown_article_id():
    articles = [article(1, "대표 기사"), article(2, "후보 기사")]

    def chat_client(messages):
        return _reply([2, 99])

    with pytest.raises(NewsGroupingError, match="넘기지 않은 기사 ID"):
        group_news_articles_by_llm(articles, chat_client=chat_client)


def test_group_news_articles_by_llm_rejects_broken_json():
    articles = [article(1, "대표 기사"), article(2, "후보 기사")]

    def chat_client(messages):
        return {"message": {"content": "그룹을 나눌 수 없습니다"}}

    with pytest.raises(NewsGroupingError):
        group_news_articles_by_llm(articles, chat_client=chat_client)


def test_assign_representative_articles_uses_injected_grouper():
    first = article(1, "기사 1")
    second = article(2, "기사 2")

    groups = assign_representative_articles(
        [first, second], grouper=lambda items: [list(items)]
    )

    assert [[item.id for item in group] for group in groups] == [[1, 2]]
    assert second.representative_article_id == first.id
