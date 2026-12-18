from app.services.wiki_diff import compare_sections


def test_compare_sections_detects_added_modified_deleted():
    previous = {
        "개요": "가수이다.",
        "활동": "2025년 공연",
        "여담": "예전 내용",
    }
    current = {
        "개요": "대한민국의 가수이다.",
        "활동": "2025년 공연",
        "음반": "2026년 신곡",
    }

    changes = compare_sections(previous, current)

    assert {(c["section"], c["change_type"]) for c in changes} == {
        ("개요", "modified"),
        ("여담", "deleted"),
        ("음반", "added"),
    }

