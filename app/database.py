"""DB 연결을 만들고 세션을 꺼내주는 곳.

앱 전체에서 DB를 다루는 물건은 세 개뿐이고, 역할이 다르다.

    Base          테이블 정의의 부모. models.py의 클래스들이 이걸 상속하면
                  SQLAlchemy가 "이건 테이블이다"라고 인식한다.
    engine        DB로 가는 통로. 프로세스당 하나만 만든다.
    SessionLocal  세션 공장. 세션은 "작업 한 묶음"이고 요청마다 새로 만든다.

세션을 요청마다 새로 만드는 이유는, 세션이 트랜잭션의 단위이기 때문이다.
A 요청이 저장하다 실패했을 때 B 요청까지 같이 되돌아가면 안 된다.
"""

from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    """모든 테이블 클래스의 부모.

    models.py에서 `class NewsRun(Base)`라고 쓰면 SQLAlchemy가 이 클래스를
    news_runs 테이블과 연결한다.
    """


settings = get_settings()
if settings.database_url.startswith("sqlite:///"):
    db_path = settings.database_url.removeprefix("sqlite:///")
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)

# SQLite는 기본적으로 "연결을 만든 스레드에서만 써라"고 막는다. FastAPI는 요청을
# 여러 스레드에서 처리하므로 이 제한을 풀어준다. 다른 DB에는 해당 없는 옵션이다.
# timeout은 잠긴 DB가 풀리기를 기다리는 시간이다. 기본 5초는 밀린 수집 작업이
# 한꺼번에 깨어날 때 모자랐다
# (docs/retrospectives/stuck-running-run-blocks-collection.md).
connect_args = (
    {"check_same_thread": False, "timeout": 30}
    if settings.database_url.startswith("sqlite")
    else {}
)
engine = create_engine(settings.database_url, connect_args=connect_args)

# autoflush=False        쿼리할 때마다 미저장 변경을 자동으로 밀어넣지 않는다.
#                        언제 DB에 쓰이는지를 commit() 위치로만 통제하기 위해서다.
# expire_on_commit=False commit 뒤에도 객체 값을 그대로 읽을 수 있게 한다.
#                        True면 commit 직후 article.title 같은 접근이 다시 쿼리를 낸다.
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def migrate_news_article_column_names() -> None:
    if not settings.database_url.startswith("sqlite"):
        return
    inspector = inspect(engine)
    if "news_articles" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("news_articles")}
    renames = {
        "summary": "content",
        "published_at": "pub_date",
        "representative_article_id": "representative_news_id",
    }
    with engine.begin() as connection:
        for old_name, new_name in renames.items():
            if old_name in columns and new_name not in columns:
                connection.execute(
                    text(f'ALTER TABLE news_articles RENAME COLUMN "{old_name}" TO "{new_name}"')
                )
                columns.remove(old_name)
                columns.add(new_name)


def migrate_youtube_video_columns() -> None:
    if not settings.database_url.startswith("sqlite"):
        return
    inspector = inspect(engine)
    if "youtube_videos" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("youtube_videos")}
    additions = {
        "duration_seconds": "INTEGER",
        "video_format": "VARCHAR(20) NOT NULL DEFAULT 'unknown'",
        "format_reason": "VARCHAR(30) NOT NULL DEFAULT 'unclassified'",
    }
    with engine.begin() as connection:
        for name, definition in additions.items():
            if name not in columns:
                connection.execute(
                    text(f'ALTER TABLE youtube_videos ADD COLUMN "{name}" {definition}')
                )


migrate_news_article_column_names()
migrate_youtube_video_columns()


def get_db():
    """FastAPI가 요청마다 호출하는 세션 공급자.

    라우터에 `db: Session = Depends(get_db)`라고 쓰면 FastAPI가 요청이 들어올 때
    이 함수를 부르고, `yield`가 넘겨준 세션을 그 라우터에 전달한다. 응답을 다
    보내고 나면 `finally`가 실행되어 세션이 닫힌다.

    return이 아니라 yield인 이유가 여기 있다. 함수가 요청 처리 전후로 나뉘어
    실행되어야 뒷정리를 맡길 수 있다.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

