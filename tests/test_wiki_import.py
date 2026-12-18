from app.services.wiki_service import build_imported_document


def test_build_imported_document_normalizes_sections():
    result = build_imported_document(
        "A아티스트",
        {" 개요 ": "  대한민국의   가수다. ", "빈 문단": "   "},
    )

    assert result.sections == {"개요": "대한민국의 가수다."}
    assert result.normalized_content == "## 개요\n대한민국의 가수다."
