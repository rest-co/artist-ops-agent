"""수집한 뉴스를 HTML 메일로 보낸다.

같은 수집 실행에 대해서는 한 번만 보낸다. 작업 스케줄러가 재시도하거나 사람이
버튼을 두 번 눌러도 중복 발송되지 않아야 하기 때문이다.
"""

import re
import smtplib
import ssl
from collections.abc import Callable, Sequence
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import NewsArticle, NewsMailLog, NewsRun


class NewsMailError(RuntimeError):
    pass


def group_by_representative(
    articles: Sequence[NewsArticle],
) -> list[list[NewsArticle]]:
    """대표 기사를 앞에 두고 같은 이슈끼리 묶는다."""
    groups: dict[int, list[NewsArticle]] = {}
    for article in articles:
        key = article.representative_article_id or article.id
        groups.setdefault(key, []).append(article)
    ordered: list[list[NewsArticle]] = []
    for key, members in groups.items():
        members.sort(key=lambda item: (item.id != key, item.id))
        ordered.append(members)
    ordered.sort(key=lambda group: (-len(group), group[0].id))
    return ordered


def _escape(text: str | None) -> str:
    return (
        (text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


FONT_STACK = (
    "-apple-system,BlinkMacSystemFont,'Apple SD Gothic Neo','Malgun Gothic',"
    "'맑은 고딕',sans-serif"
)


def _truncate(text: str | None, limit: int = 40) -> str:
    value = (text or "").strip()
    return value if len(value) <= limit else value[:limit] + "…"


def _summary_html(summary: str | None) -> str:
    """요약을 줄 단위로 그린다. `1.`처럼 번호로 시작하는 줄은 항목 머리로 본다."""
    if not summary:
        return (
            '<div style="margin:4px 0 0;color:#9aa0a6;font-size:14px;">'
            "요약이 만들어지지 않았습니다.</div>"
        )
    rows = []
    for line in (item.strip() for item in summary.splitlines()):
        if not line:
            continue
        is_heading = bool(re.match(r"^\d+\.", line))
        margin = "10px 0 0" if is_heading and rows else "0"
        rows.append(
            f'<div style="margin:{margin};color:#3c4043;font-size:14px;'
            f'line-height:1.62;">{_escape(line)}</div>'
        )
    return "".join(rows)


def _lead_row(article: NewsArticle) -> str:
    """그룹의 대표 기사. 제목과 요약을 모두 보여준다."""
    return (
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
        'width="100%" style="margin:0;"><tr>'
        '<td valign="top" width="28" style="padding:10px 0;color:#9aa0a6;'
        'font-size:14px;line-height:1.5;">1</td>'
        '<td valign="top" style="padding:10px 12px 10px 0;">'
        f'<a href="{_escape(article.link)}" style="color:#1a1a1a;text-decoration:none;'
        'font-size:15px;font-weight:700;line-height:1.5;">'
        f"{_escape(_truncate(article.title))}</a>"
        f'<div style="margin:6px 0 0;">{_summary_html(article.summary)}</div>'
        "</td>"
        '<td valign="middle" width="16" style="color:#b0b5ba;font-size:18px;'
        'text-align:right;">&rsaquo;</td>'
        "</tr></table>"
    )


def _related_rows(articles: Sequence[NewsArticle]) -> str:
    """같은 이슈의 나머지 기사. 요약은 겹치므로 제목 링크만 둔다.

    제목은 자르지 않는다. 잘못 묶인 기사를 제목만 보고 알아챌 수 있어야 한다.
    """
    if not articles:
        return ""
    rows = "".join(
        '<tr>'
        f'<td valign="top" width="28" style="padding:6px 0;color:#9aa0a6;'
        f'font-size:14px;line-height:1.5;">{number}</td>'
        '<td valign="top" style="padding:6px 12px 6px 0;">'
        f'<a href="{_escape(article.link)}" style="color:#3c4043;text-decoration:none;'
        'font-size:14px;line-height:1.55;">'
        f"{_escape(article.title)}</a></td>"
        '<td valign="middle" width="16" style="color:#c4c9ce;font-size:16px;'
        'text-align:right;">&rsaquo;</td>'
        "</tr>"
        for number, article in enumerate(articles, start=2)
    )
    return (
        '<div style="margin:10px 0 0;padding:12px 0 0;border-top:1px solid #e4e6ea;">'
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
        f'width="100%">{rows}</table></div>'
    )


def build_newsletter_html(
    keyword: str,
    window_start: datetime,
    window_end: datetime,
    groups: Sequence[Sequence[NewsArticle]],
) -> str:
    cards = []
    for index, group in enumerate(groups, start=1):
        rows = _lead_row(group[0]) + _related_rows(group[1:])
        cards.append(
            '<div style="background:#f4f5f7;border-radius:12px;padding:20px 24px;'
            'margin:0 0 16px;">'
            '<div style="margin:0 0 10px;color:#1b64da;font-size:14px;font-weight:700;">'
            f"연관 뉴스 {index}번 · {len(group)}건</div>"
            f"{rows}"
            "</div>"
        )

    body = "".join(cards) or (
        '<div style="background:#f4f5f7;border-radius:12px;padding:24px;'
        'color:#5f6368;font-size:14px;">수집된 기사가 없습니다.</div>'
    )
    return (
        f'<div style="max-width:760px;margin:0 auto;padding:28px 24px 40px;'
        f'font-family:{FONT_STACK};background:#ffffff;">'
        f'<h1 style="margin:0 0 8px;font-size:30px;font-weight:800;color:#111111;'
        f'letter-spacing:-.02em;line-height:1.25;">'
        f"{window_end:%Y-%m-%d} {_escape(keyword)} 네이버 검색 결과</h1>"
        f'<div style="margin:0 0 20px;color:#8a8f98;font-size:14px;">'
        f"{window_start:%Y-%m-%d %H:%M:%S} ~ {window_end:%Y-%m-%d %H:%M:%S}</div>"
        f"{body}"
        "</div>"
    )


def send_via_smtp(
    settings: Settings, recipients: list[str], subject: str, html: str
) -> None:
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = formataddr(("Artist Ops Agent", settings.naver_email))
    message["To"] = ", ".join(recipients)
    message.set_content("HTML을 지원하는 메일 앱에서 확인해 주세요.")
    message.add_alternative(html, subtype="html")
    try:
        with smtplib.SMTP_SSL(
            settings.smtp_host, settings.smtp_port, context=ssl.create_default_context()
        ) as server:
            server.login(settings.naver_email, settings.naver_password)
            server.send_message(message)
    except (smtplib.SMTPException, OSError) as exc:
        raise NewsMailError(f"메일 발송 실패: {exc}") from exc


def send_news_mail(
    db: Session,
    settings: Settings,
    run: NewsRun,
    *,
    sender: Callable[[Settings, list[str], str, str], None] = send_via_smtp,
) -> dict:
    """수집 결과를 메일로 보낸다. 보낼 것이 없으면 보내지 않는다."""
    if not settings.mail_configured():
        raise NewsMailError(
            "메일 설정이 없습니다. NAVER_EMAIL과 NAVER_PASSWORD를 확인해 주세요."
        )

    already = db.scalar(select(NewsMailLog).where(NewsMailLog.run_id == run.id))
    if already is not None:
        return {"sent": False, "reason": "이미 발송한 수집 결과입니다.", "run_id": run.id}

    if run.status != "completed":
        return {"sent": False, "reason": f"수집이 완료되지 않았습니다 (status={run.status})", "run_id": run.id}

    articles = list(
        db.scalars(
            select(NewsArticle)
            .where(NewsArticle.run_id == run.id)
            .order_by(NewsArticle.id)
        )
    )
    if not articles:
        return {"sent": False, "reason": "수집된 기사가 없습니다.", "run_id": run.id}

    groups = group_by_representative(articles)
    html = build_newsletter_html(run.keyword, run.window_start, run.window_end, groups)
    subject = f"{run.window_end:%Y-%m-%d} {run.keyword} 네이버 검색 결과"
    recipients = settings.mail_recipients()

    sender(settings, recipients, subject, html)

    db.add(
        NewsMailLog(
            run_id=run.id,
            recipients=", ".join(recipients),
            article_count=len(articles),
            group_count=len(groups),
        )
    )
    db.commit()
    return {
        "sent": True,
        "run_id": run.id,
        "recipients": recipients,
        "article_count": len(articles),
        "group_count": len(groups),
    }


def send_latest_news_mail(db: Session, settings: Settings, **kwargs) -> dict:
    """가장 최근에 완료된 수집 결과를 보낸다."""
    run = db.scalar(
        select(NewsRun)
        .where(NewsRun.status == "completed")
        .order_by(NewsRun.window_end.desc(), NewsRun.id.desc())
        .limit(1)
    )
    if run is None:
        return {"sent": False, "reason": "완료된 수집 결과가 없습니다."}
    return send_news_mail(db, settings, run, **kwargs)
