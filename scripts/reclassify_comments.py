"""저장된 YouTube 댓글을 현재 프롬프트로 다시 분류한다.

프롬프트를 고쳐도 이미 쌓인 라벨은 그대로 남는다(ADR-0033). 그래서 화면의
"반복 악성행동 계정 후보"에는 옛 기준으로 걸린 댓글이 계속 보인다. 이 스크립트는
그 라벨을 다시 매기고, 계정의 `suspected_abusive_count`와 `review_status`를
처음부터 다시 센다.

    docker compose exec api python -m scripts.reclassify_comments --dry-run
    docker compose exec api python -m scripts.reclassify_comments

기본값은 지금 악성으로 찍힌 댓글만 다시 본다. `--all`은 분석이 끝난 댓글을
전부 다시 본다(과소검출까지 보려면, 다만 수천 건이라 오래 걸린다).
사람이 내린 판단(`confirmed`·`excluded`)은 건드리지 않는다.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter

from sqlalchemy import select

from app.config import get_settings
from app.database import SessionLocal
from app.models import ReviewTask, YouTubeComment, YouTubeCommentAuthor
from app.services.youtube_analysis import ATTACK_ABUSE_TYPES
from app.services.youtube_pipeline import _configured_analyzer

DECIDED = ("confirmed", "excluded")


def _targets(db, every: bool) -> list[YouTubeComment]:
    query = select(YouTubeComment).where(YouTubeComment.analysis_status == "completed")
    if not every:
        query = query.where(
            YouTubeComment.abuse_type.is_not(None),
            YouTubeComment.abuse_type != "none",
        )
    return list(db.scalars(query.order_by(YouTubeComment.id)).all())


def _recount_authors(db) -> Counter:
    """집계를 증분이 아니라 댓글 전체에서 다시 센다."""
    moved = Counter()
    for author in db.scalars(select(YouTubeCommentAuthor)).all():
        flagged = db.scalars(
            select(YouTubeComment.risk_level).where(
                YouTubeComment.author_channel_id == author.author_channel_id,
                YouTubeComment.abuse_type.in_(ATTACK_ABUSE_TYPES),
            )
        ).all()
        author.suspected_abusive_count = len(flagged)
        if author.review_status in DECIDED:
            continue
        if "high" in flagged or len(flagged) >= 2:
            status = "review_required"
        elif len(flagged) == 1:
            status = "watch"
        else:
            status = "normal"
        if status != author.review_status:
            moved[f"{author.review_status} -> {status}"] += 1
            author.review_status = status
    return moved


def main() -> None:
    parser = argparse.ArgumentParser(description="저장된 댓글을 현재 프롬프트로 다시 분류한다")
    parser.add_argument("--all", action="store_true", help="악성으로 찍힌 것만이 아니라 분석된 댓글 전부")
    parser.add_argument("--dry-run", action="store_true", help="DB에 쓰지 않고 결과만 센다")
    parser.add_argument("--recount-only", action="store_true", help="다시 분류하지 않고 집계와 검토 상태만 다시 센다")
    args = parser.parse_args()

    settings = get_settings()
    _, base_url, model = settings.generation_endpoint(settings.youtube_ollama_model)
    analyze = _configured_analyzer(settings)
    batch_size = settings.youtube_analysis_batch_size

    with SessionLocal() as db:
        comments = _targets(db, args.all)
        by_id = {comment.comment_id: comment for comment in comments}
        print(f"대상 {len(comments)}건, 배치 {batch_size}")

        changed = Counter()
        items = [] if args.recount_only else [
            (comment.comment_id, comment.text) for comment in comments
        ]
        for start in range(0, len(items), batch_size):
            analyses = analyze(
                items[start : start + batch_size], base_url=base_url, model=model
            )
            for analysis in analyses:
                comment = by_id[analysis.comment_id]
                changed[f"{comment.abuse_type} -> {analysis.abuse_type}"] += 1
                comment.sentiment = analysis.sentiment
                comment.category = analysis.category
                comment.risk_level = analysis.risk_level
                comment.abuse_type = analysis.abuse_type
                comment.confidence = analysis.confidence
                comment.keywords_json = json.dumps(analysis.keywords, ensure_ascii=False)
            if not args.dry_run:
                db.commit()
            print(f"  {min(start + batch_size, len(items))}/{len(items)}", flush=True)

        moved = _recount_authors(db)
        db.flush()  # autoflush=False 다. 밀어넣지 않으면 아래 조회가 옛 상태를 본다.
        keep = set(
            db.scalars(
                select(YouTubeCommentAuthor.author_channel_id).where(
                    YouTubeCommentAuthor.review_status.in_(("watch", "review_required"))
                )
            ).all()
        )
        stale = [
            task
            for task in db.scalars(
                select(ReviewTask).where(
                    ReviewTask.target_type == "youtube_author",
                    ReviewTask.status == "pending",
                )
            ).all()
            if task.target_id not in keep
        ]
        for task in stale:
            db.delete(task)

        print("\n라벨 변화")
        for label, count in changed.most_common():
            print(f"  {label}: {count}")
        print("\n계정 상태 변화")
        for label, count in moved.most_common():
            print(f"  {label}: {count}")
        print(f"\n남은 후보 계정 {len(keep)}명, 지운 검토 항목 {len(stale)}건")

        if args.dry_run:
            db.rollback()
            print("dry-run: 아무것도 쓰지 않았다")
        else:
            db.commit()


if __name__ == "__main__":
    main()
