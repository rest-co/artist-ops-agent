from datetime import datetime

from app.models import NewsArticle


def test_news_article_uses_newsletter_column_names():
    article = NewsArticle(
        run_id=1,
        title="제목",
        description="설명",
        link="https://news.example/1",
        pub_date=datetime(2026, 8, 7),
        body="본문",
        content="요약",
        representative_news_id=2,
    )

    assert article.pub_date == datetime(2026, 8, 7)
    assert article.content == "요약"
    assert article.representative_news_id == 2
