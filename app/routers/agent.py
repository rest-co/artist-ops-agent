import json
from datetime import datetime, time

from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import ChatMessage, YouTubeComment, YouTubeVideo, WikiDocument
from app.schemas import UnifiedAgentRequest

from app.services.news_coverage import answer_coverage_question, is_coverage_question
from app.services.news_rag_service import embed_news_texts
from app.services.news_search_service import answer_news_question
from app.services.ollama import chat
from app.services.question_rewrite import rewrite_question
from app.services.wiki_agent import run_agent_chat
from app.services.agent_loop import run_agent_loop

router = APIRouter(prefix="/api/agent", tags=["agent"])


YOUTUBE_MARKERS = ("유튜브", "youtube", "영상", "댓글", "악성 의심", "긍정 반응", "shorts", "쇼츠")
WIKI_MARKERS = ("나무위키", "위키", "문서", "스냅샷", "문단", "변경 내역", "프로필")
NEWS_MARKERS = ("뉴스", "기사", "보도", "언론", "헤드라인")

# 단일 영역 판정의 우선순위는 이 순서다. 바꾸면 라우팅 결과가 바뀐다.
AREA_MARKERS = {"youtube": YOUTUBE_MARKERS, "wiki": WIKI_MARKERS, "news": NEWS_MARKERS}

AREA_LABELS = {"news": "뉴스", "wiki": "나무위키", "youtube": "YouTube"}


def _route(message: str) -> str:
    """의도가 분명한 말만 규칙으로 보내고, 아니면 어느 영역인지 단정하지 않는다.

    예전에는 아무것도 걸리지 않으면 뉴스로 보냈다. 그래서 인물 정보를 묻는
    질문이 뉴스에서만 검색되고 `내용이 없다`는 답을 받았다.
    """
    # 수집 여부를 묻는 질문은 찾을 게 아니라 세면 된다. 검색으로 보내면
    # 비슷해 보이는 기사를 집어와 없는 것을 없다고 단정한다.
    if is_coverage_question(message):
        return "coverage"

    text = message.lower()
    hit = [area for area, markers in AREA_MARKERS.items() if any(word in text for word in markers)]
    if len(hit) > 1:
        # 두 영역을 함께 물었다. 한쪽만 보면 반쪽 답이 나가므로 루프로 보낸다.
        # 이것도 규칙 판정이다. 애매해서가 아니라 분명해서 보낸다(ADR-0003).
        return "loop"
    if hit:
        return hit[0]
    return "auto"


def _recent_history(db: Session, conversation_id: str, turns: int = 3) -> list[dict]:
    """직전 대화만 본다.

    전체를 넣으면 재작성이 오래된 주제로 끌려간다. 저장은 계속 쌓되 읽는 범위만
    자른다.
    """
    rows = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.conversation_id == conversation_id)
        .order_by(ChatMessage.id.desc())
        .limit(turns * 2)
    ).all()
    return [{"role": row.role, "content": row.content} for row in reversed(rows)]


def _has_evidence(result: dict) -> bool:
    return bool(result.get("sources") or result.get("articles"))


def _with_question(result: dict, message: str, question: str) -> dict:
    """무엇으로 검색했는지 숨기지 않는다. 바뀌었을 때만 알린다."""
    return result if question == message else {**result, "question": question}


def _with_area(result: dict, area: str) -> dict:
    """어느 영역을 찾아본 결과인지 남긴다.

    근거를 못 찾았을 때 `데이터가 없다`로 읽히지 않도록 검색 범위를 함께 알린다.
    """
    labelled = {**result, "area": area}
    if not _has_evidence(result):
        labelled["answer"] = (
            f"{result['answer']} ({AREA_LABELS[area]} 데이터에서 찾은 결과입니다.)"
        )
    return labelled


def _news(db: Session, message: str, settings) -> dict:
    provider, base_url, model = settings.generation_endpoint(settings.news_ollama_model)
    return answer_news_question(
        db,
        message,
        query_embedder=lambda question: embed_news_texts(
            [question], settings.ollama_base_url, settings.news_embedding_model
        )[0],
        chat_client=lambda messages: chat(
            base_url, model, messages, json_format=True, provider=provider
        ),
        embedding_model=settings.news_embedding_model,
        top_k=10,
    ) | {"tool_name": "search_news"}


def _youtube(db: Session, message: str) -> dict:
    active = db.scalar(select(YouTubeVideo).where(YouTubeVideo.monitoring_status == "active"))
    if active is None:
        return {"answer": "현재 활성 YouTube 영상이 없습니다.", "sources": [], "tool_name": "get_youtube_reaction"}
    comments = db.scalars(
        select(YouTubeComment).where(YouTubeComment.video_id == active.video_id).order_by(YouTubeComment.published_at.desc())
    ).all()
    now = datetime.now(ZoneInfo("Asia/Seoul"))
    today_start = datetime.combine(now.date(), time.min)
    today_count = sum(
        today_start <= (comment.published_at.replace(tzinfo=None) if comment.published_at.tzinfo else comment.published_at) <= now.replace(tzinfo=None)
        for comment in comments
    )
    sentiments = {"positive": 0, "neutral": 0, "negative": 0}
    for comment in comments:
        if comment.sentiment in sentiments:
            sentiments[comment.sentiment] += 1
    format_label = {"shorts": "Shorts 추정", "video": "일반 영상", "unknown": "유형 미분류"}.get(active.video_format, "유형 미분류")
    if "오늘" in message:
        answer = f"현재 활성 영상의 오늘 추가 댓글은 {today_count}건이야. 기준: 한국시간 {now.date()} 00:00부터 현재까지."
    elif "댓글" in message or "반응" in message:
        answer = f"현재 활성 영상은 '{active.title}'({format_label})이고, 저장된 댓글은 {len(comments)}건이야. 오늘 추가 댓글은 {today_count}건이야. 감정 분석 결과는 긍정 {sentiments['positive']}건, 중립 {sentiments['neutral']}건, 부정 {sentiments['negative']}건이야."
    else:
        answer = f"현재 활성 영상은 '{active.title}'({format_label})이야. 저장된 댓글은 {len(comments)}건이고 오늘 추가 댓글은 {today_count}건이야."
    return {
        "answer": answer,
        "articles": [],
        "group_articles": [],
        "sources": [{"type": "youtube", "video_id": active.video_id, "title": active.title, "video_format": active.video_format, "format_reason": active.format_reason}],
        "tool_name": "get_youtube_reaction",
    }


def _wiki(db: Session, message: str, settings, context: dict) -> dict:
    document_id = context.get("document_id")
    if document_id is None:
        document_id = db.scalar(select(WikiDocument.id).where(WikiDocument.enabled.is_(True)).order_by(WikiDocument.id))
    if document_id is None:
        return {"answer": "현재 등록된 나무위키 문서가 없습니다.", "sources": [], "tool_name": "search_wiki"}
    result = run_agent_chat(db, message, {**context, "document_id": document_id}, settings)
    return {**result, "tool_name": result.get("tool_name") or "search_wiki"}


def _auto(db: Session, message: str, settings, context: dict) -> dict:
    """영역이 분명하지 않은 질문은 나무위키를 먼저 찾고, 없으면 뉴스를 찾는다."""
    wiki_result = _wiki(db, message, settings, context)
    if _has_evidence(wiki_result):
        return _with_area(wiki_result, "wiki")
    news_result = _news(db, message, settings)
    if _has_evidence(news_result):
        return _with_area(news_result, "news")
    return {
        **news_result,
        "answer": "나무위키와 뉴스 어느 쪽에서도 관련 내용을 찾지 못했습니다.",
        "area": "wiki+news",
    }


def _tools(db: Session, settings, context: dict) -> dict:
    """루프가 고를 수 있는 도구. DB 세션과 화면 문맥을 여기서 묶는다."""
    return {
        "search_news": lambda query: _news(db, query, settings),
        "get_youtube_reaction": lambda query: _youtube(db, query),
        "search_wiki_document": lambda query: _wiki(db, query, settings, context),
        "count_news_coverage": lambda query: answer_coverage_question(db, query),
    }


@router.post("/loop")
def agent_loop_chat(payload: UnifiedAgentRequest, db: Session = Depends(get_db)):
    """도구를 여러 번 부를 수 있는 경로. 두 영역을 엮는 질문을 위해 둔다.

    기존 /chat 은 그대로 둔다. 규칙으로 바로 답하는 질문은 그쪽이 빠르고
    LLM을 쓰지 않는다(ADR-0003).
    """
    message = payload.message.strip()
    if not message:
        raise HTTPException(422, "질문을 입력해 주세요.")
    settings = get_settings()
    conversation_id = payload.conversation_id or str(uuid4())
    context = payload.context or {}
    history = _recent_history(db, conversation_id)
    db.add(ChatMessage(conversation_id=conversation_id, document_id=context.get("document_id"), role="user", content=message))
    db.commit()

    try:
        question = rewrite_question(message, history, settings)
        result = run_agent_loop(question, _tools(db, settings, context), settings)
    except (RuntimeError, ValueError, KeyError) as exc:
        raise HTTPException(502, str(exc)) from exc

    db.add(ChatMessage(
        conversation_id=conversation_id,
        document_id=context.get("document_id"),
        role="assistant",
        content=result["answer"],
        sources_json=json.dumps(result.get("sources", []), ensure_ascii=False),
        tool_name=result.get("tool_name"),
    ))
    db.commit()
    return _with_question({"conversation_id": conversation_id, **result}, message, question)


@router.post("/chat")
def unified_agent_chat(payload: UnifiedAgentRequest, db: Session = Depends(get_db)):
    message = payload.message.strip()
    if not message:
        raise HTTPException(422, "질문을 입력해 주세요.")
    settings = get_settings()
    conversation_id = payload.conversation_id or str(uuid4())
    context = payload.context or {}
    # 재작성에 방금 받은 질문이 섞이지 않게 저장보다 먼저 읽는다.
    history = _recent_history(db, conversation_id)
    db.add(ChatMessage(conversation_id=conversation_id, document_id=context.get("document_id"), role="user", content=message))
    db.commit()
    try:
        # 라우팅·검색·답변이 같은 문장을 보게 한다. 검색어는 이 문장 그대로 쓰인다.
        question = rewrite_question(message, history, settings)
        tool = _route(question)
        if tool == "coverage":
            result = {**answer_coverage_question(db, question), "area": "news"}
        elif tool == "loop":
            # 두 영역을 엮는 질문만 여기로 온다. 한 영역으로 끝나는 질문은
            # 아래 규칙 경로가 그대로 처리한다. 루프는 매번 모델을 부른다.
            result = {**run_agent_loop(question, _tools(db, settings, context), settings), "area": "loop"}
        elif tool == "auto":
            result = _auto(db, question, settings, context)
        elif tool == "news":
            result = _with_area(_news(db, question, settings), "news")
        elif tool == "youtube":
            result = _with_area(_youtube(db, question), "youtube")
        else:
            result = _with_area(_wiki(db, question, settings, context), "wiki")
    except (RuntimeError, ValueError, KeyError) as exc:
        raise HTTPException(502, str(exc)) from exc
    db.add(ChatMessage(conversation_id=conversation_id, document_id=context.get("document_id"), role="assistant", content=result["answer"], sources_json=json.dumps(result.get("sources", []), ensure_ascii=False), tool_name=result.get("tool_name")))
    db.commit()
    return _with_question({"conversation_id": conversation_id, **result}, message, question)
