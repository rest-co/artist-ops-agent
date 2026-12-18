from datetime import date, datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database import Base
from app.models import NewsArticle, NewsChunk
from app.services.news_rag_service import pack_embedding
from app.services.news_search_service import (
    NOT_FOUND_ANSWER,
    _grounded_answer,
    answer_news_question,
    extract_date_range,
    get_group_articles,
    merge_chunk_matches,
)


def article(**overrides) -> NewsArticle:
    values = {
        "id": 1,
        "run_id": 1,
        "title": "A아티스트 신곡 기사",
        "description": "새 싱글 소식",
        "link": "https://news.example/1",
        "original_link": None,
        "published_at": datetime(2026, 7, 21, 9, 0),
        "body": "신곡을 발표했다.",
        "summary": "신곡 요약",
        "representative_article_id": None,
    }
    values.update(overrides)
    return NewsArticle(**values)


def test_extract_date_range_supports_korean_year_month_and_recent_days():
    month = extract_date_range("2026년 7월 콘서트 기사")
    recent = extract_date_range("최근 7일 인터뷰", today=date(2026, 8, 5))

    assert (month.start, month.end) == (date(2026, 7, 1), date(2026, 8, 1))
    assert (recent.start, recent.end) == (date(2026, 7, 30), date(2026, 8, 6))


def test_merge_chunk_matches_returns_one_article_with_all_matched_chunk_indexes():
    merged = merge_chunk_matches(
        [
            {"metadata": {"article_id": 10, "chunk_index": 1}, "distance": 0.2},
            {"metadata": {"article_id": 10, "chunk_index": 0}, "distance": 0.1},
            {"metadata": {"article_id": 11, "chunk_index": 0}, "distance": 0.3},
        ]
    )

    assert merged == [
        {"article_id": 10, "matched_chunks": [0, 1], "distance": 0.1},
        {"article_id": 11, "matched_chunks": [0], "distance": 0.3},
    ]


def test_get_group_articles_includes_representative_and_children_in_date_order():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all(
            [
                article(id=1, published_at=datetime(2026, 7, 21, 10, 0)),
                article(
                    id=2,
                    title="같은 신곡 보도",
                    link="https://news.example/2",
                    representative_article_id=1,
                    published_at=datetime(2026, 7, 21, 11, 0),
                ),
                article(
                    id=3,
                    title="다른 기사",
                    link="https://news.example/3",
                    published_at=datetime(2026, 7, 22, 10, 0),
                ),
            ]
        )
        db.commit()
        grouped = get_group_articles(db, [1])

    assert [item.id for item in grouped] == [1, 2]


def chunk(article_id: int, chunk_index: int, vector: list[float]) -> NewsChunk:
    return NewsChunk(
        article_id=article_id,
        chunk_index=chunk_index,
        embedding=pack_embedding(vector),
        embedding_model="embed",
    )


def test_latest_news_question_uses_newest_db_articles_before_vector_search():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all(
            [
                article(id=1, published_at=datetime(2026, 7, 21, 9, 0)),
                article(
                    id=2,
                    title="최신 A아티스트 행사 기사",
                    link="https://news.example/latest",
                    published_at=datetime(2026, 8, 9, 12, 0),
                    summary="오늘 공개된 행사 소식",
                ),
            ]
        )
        db.commit()
        result = answer_news_question(
            db,
            "최신 뉴스 알려줘",
            query_embedder=lambda _: (_ for _ in ()).throw(AssertionError("vector search should be skipped")),
            chat_client=lambda _: {"message": {"content": '{"answer":"최신 행사 소식입니다."}'}},
            embedding_model="embed",
        )

    assert result["articles"][0]["article_id"] == 2
    assert result["answer"] == "최신 행사 소식입니다."


def test_answer_news_question_returns_not_found_without_calling_llm_when_no_chunk_matches():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        result = answer_news_question(
            db,
            "콘서트 일정이 있었어?",
            query_embedder=lambda _: [0.1],
            chat_client=lambda *_: (_ for _ in ()).throw(AssertionError("LLM should not run")),
            embedding_model="embed",
        )

    assert result == {"answer": NOT_FOUND_ANSWER, "articles": [], "group_articles": []}


def test_answer_news_question_merges_chunks_and_returns_requested_group_articles():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all(
            [
                article(id=1),
                article(
                    id=2,
                    title="같은 신곡 보도",
                    link="https://news.example/2",
                    representative_article_id=1,
                    published_at=datetime(2026, 7, 21, 11, 0),
                ),
            ]
        )
        db.add_all([chunk(1, 0, [1.0, 0.0]), chunk(1, 1, [0.9, 0.1])])
        db.commit()
        result = answer_news_question(
            db,
            "신곡 관련 기사와 같은 뉴스도 모두 알려줘",
            query_embedder=lambda _: [1.0, 0.0],
            chat_client=lambda *_: {"message": {"content": '{"answer":"신곡 기사입니다."}'}},
            embedding_model="embed",
            include_group_articles=True,
        )

    assert result["articles"] == [
        {
            "article_id": 1,
            "news_group_id": 1,
            "title": "A아티스트 신곡 기사",
            "pub_date": "2026-07-21T09:00:00",
            "link": "https://news.example/1",
            "summary": "신곡 요약",
            "matched_chunks": [0, 1],
        }
    ]
    assert [item["article_id"] for item in result["group_articles"]] == [1, 2]
    assert result["answer"] == "신곡 기사입니다."


def test_grounded_answer_preserves_plain_text_llm_answer_when_json_decoding_fails():
    answer = _grounded_answer(
        "문근영이랑 같이 나온 프로그램 이름 뭐야?",
        [
            {
                "title": "문근영·A아티스트, 우리들의 발라드2 출연",
                "pub_date": "2026-08-04T16:37:00",
                "summary": "문근영과 A아티스트이 우리들의 발라드2에 출연한다.",
                "link": "https://news.example/1",
            }
        ],
        chat_client=lambda _: {"message": {"content": "우리들의 발라드2입니다."}},
    )

    assert answer == "우리들의 발라드2입니다."


def test_concert_schedule_question_uses_the_matching_article_sentence_without_calling_llm():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(
            article(
                summary="- 11월 21일과 22일 서울 올림픽공원 KSPO돔에서 연말 단독 콘서트를 개최한다."
            )
        )
        db.add(chunk(1, 0, [1.0, 0.0]))
        db.commit()
        result = answer_news_question(
            db,
            "A아티스트 콘서트 일정 알려줘",
            query_embedder=lambda _: [1.0, 0.0],
            chat_client=lambda *_: (_ for _ in ()).throw(AssertionError("LLM should not run")),
            embedding_model="embed",
        )

    assert result["answer"] == "11월 21일과 22일 서울 올림픽공원 KSPO돔에서 연말 단독 콘서트를 개최한다."
