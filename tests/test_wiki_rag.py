import math

from app.services.wiki_rag import (
    build_chunks,
    cosine_similarity,
    hybrid_search,
)


def test_build_chunks_preserves_section_and_splits_paragraphs():
    chunks = build_chunks(
        {
            "군 복무": "군에 입대하여 복무하였다.\n\n복무를 마치고 전역했다.",
            "학력": "휘문중학교를 졸업했다.",
        },
        max_chars=100,
    )

    assert [(chunk["section"], chunk["content"]) for chunk in chunks] == [
        ("군 복무", "군에 입대하여 복무하였다."),
        ("군 복무", "복무를 마치고 전역했다."),
        ("학력", "휘문중학교를 졸업했다."),
    ]
    assert [chunk["chunk_index"] for chunk in chunks] == [0, 1, 2]


def test_cosine_similarity_handles_identical_and_zero_vectors():
    assert math.isclose(cosine_similarity([1.0, 2.0], [1.0, 2.0]), 1.0)
    assert cosine_similarity([0.0, 0.0], [1.0, 2.0]) == 0.0


def test_hybrid_search_excludes_site_boilerplate():
    chunks = [
        {
            "id": 1,
            "section": "오디션",
            "content": "데뷔오디션에서 우승했다.",
            "embedding": [1.0, 0.0],
        },
        {
            "id": 2,
            "section": "둘러보기",
            "content": "This site is protected by reCAPTCHA and the Google Privacy Policy.",
            "embedding": [1.0, 0.0],
        },
        {
            "id": 3,
            "section": "둘러보기",
            "content": "namu.wiki\nContáctenos\nTérminos de uso\nOperado por umanle S.R.L.",
            "embedding": [1.0, 0.0],
        },
    ]

    results = hybrid_search("데뷔오디션 우승", [1.0, 0.0], chunks, limit=5)

    assert [item["id"] for item in results] == [1]


def test_hybrid_search_preserves_content_before_site_boilerplate():
    chunks = [
        {
            "id": 1,
            "section": "사건",
            "content": (
                "정보통신망법 관련 사건의 실제 본문이다. "
                "This site is protected by reCAPTCHA and the Google Privacy Policy."
            ),
            "embedding": [1.0, 0.0],
        }
    ]

    results = hybrid_search("정보통신망법 사건", [1.0, 0.0], chunks, limit=5)

    assert len(results) == 1
    assert results[0]["content"] == "정보통신망법 관련 사건의 실제 본문이다."


def test_hybrid_search_combines_keyword_and_vector_scores():
    chunks = [
        {
            "id": 1,
            "section": "오디션",
            "content": "데뷔오디션에 출연해 우승했다.",
            "embedding": [1.0, 0.0],
        },
        {
            "id": 2,
            "section": "학력",
            "content": "휘문중학교를 졸업했다.",
            "embedding": [0.0, 1.0],
        },
    ]

    results = hybrid_search("데뷔오디션 내용", [0.8, 0.2], chunks, limit=2)

    assert results[0]["id"] == 1
    assert results[0]["score"] > results[1]["score"]
    assert results[0]["keyword_score"] > 0
    assert results[0]["vector_score"] > results[1]["vector_score"]


def test_hybrid_search_prioritizes_latest_date_for_recent_release_question():
    chunks = [
        {
            "id": 1,
            "section": "참여 음반",
            "content": "2016년 12월 7일 발매 TITLE 듀엣곡 (With A아티스트)",
            "embedding": [1.0, 0.0],
        },
        {
            "id": 2,
            "section": "디지털 싱글",
            "content": "달리 표현할 수 없어요 디지털 싱글 2025. 10. 27.",
            "embedding": [0.2, 0.8],
        },
    ]

    results = hybrid_search(
        "지금 RAG 파일에서 확인할 수 있는 최근 발매곡이 뭐야?",
        [1.0, 0.0],
        chunks,
        limit=2,
    )

    assert [item["id"] for item in results] == [2, 1]
