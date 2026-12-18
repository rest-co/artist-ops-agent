import json
from dataclasses import dataclass

from app.services.ollama import chat


SENTIMENTS = {"positive", "neutral", "negative"}
CATEGORIES = {
    "music",
    "vocal",
    "video",
    "appearance",
    "support",
    "question",
    "criticism",
    "issue",
    "spam",
    "other",
}
RISK_LEVELS = {"none", "low", "medium", "high"}
ABUSE_TYPES = {
    "none",
    "insult",
    "harassment",
    "spam",
    "threat",
    "privacy",
    "misinformation_suspected",
}
# 분류하는 것은 아티스트를 향한 공격뿐이다(ADR-0036). 나머지 ABUSE_TYPES 는
# 모델이 옛 유형을 내놓을 때 받아만 두려고 남겨둔 것이고, 저장되지 않는다.
ATTACK_ABUSE_TYPES = ("insult", "harassment", "threat")
STOPWORDS = {
    "그냥",
    "너무",
    "노래",
    "이번",
    "영상",
    "정말",
    "진짜",
    "좋아요",
    "합니다",
    "있어요",
    "같아요",
    "그리고",
    "하지만",
    "the",
    "this",
    "that",
    "with",
    "love",
}
PARTICLES = ("으로", "에서", "에게", "까지", "부터", "처럼", "보다", "하고", "와", "과", "은", "는", "이", "가", "을", "를", "도", "에")


# 맨 앞에 `/no_think` 가 붙어 있었다. Qwen3 지시어인데 `LLM_PROVIDER` 가
# `openai_compatible` 로 바뀐 뒤로는 GPT 모델에게 그냥 글자였다. 읽는 사람이
# "사고를 끄고 있구나"로 오해하므로 지웠다. 로컬로 되돌릴 때 다시 넣으면 된다.
SYSTEM_PROMPT = """당신은 YouTube 콘텐츠 운영용 댓글 분석기입니다.
입력된 실제 댓글만 분석하고 JSON 객체만 반환하세요.
정당한 비판과 욕설·괴롭힘을 구분하세요. 부정적 평가만으로 악성 댓글로 판단하지 마세요.
실명이나 실제 신원을 추정하지 마세요.
각 입력 comment_id마다 정확히 하나의 결과를 반환하고 새로운 ID를 만들지 마세요.

반환 형식:
{"analyses":[{"comment_id":"...","sentiment":"positive|neutral|negative","category":"music|vocal|video|appearance|support|question|criticism|issue|spam|other","risk_level":"none|low|medium|high","abuse_type":"none|insult|harassment|threat","confidence":0.0,"keywords":["실제 핵심 단어"]}]}

아티스트를 향한 협박은 high, 반복 확인이 필요한 모욕은 medium 이하로 보수적으로 판단하세요.

abuse_type 은 이 영상의 아티스트를 겨냥한 모욕·괴롭힘·협박일 때만 none 이 아닙니다.
아티스트를 깎아내리는 허위 주장은 harassment 입니다.
다음은 모두 abuse_type=none, risk_level=none 입니다. 판단이 서지 않으면 none 을 고르세요.
- 광고·도배·링크 유도. 이런 글은 category=spam 으로만 적고 abuse_type 은 none 입니다
- 개인정보가 적힌 글, 출처 없는 소문. 아티스트를 깎는 주장이 아니면 none 입니다
- 욕설이 들어 있어도 ㅋㅋ·ㅎㅎ·ㅇㅈㄹ 같은 웃음 표시와 함께 영상 속 상황에 맞춘 농담인 경우
- 아티스트가 아닌 사람(영상에 함께 나온 출연자, 다른 가수, 정치인 등)의 이름이
  대상으로 적힌 말. 그 사람에게 험한 말을 해도 아티스트 보호와는 무관합니다
- 작성자 자신의 괴로움·우울·죽고 싶다는 호소, 작성자가 자기 사정을 길게 늘어놓는 글
- 소문을 묻거나 전하는 말, 아티스트를 편드는 주장, 아티스트를 걱정하는 당부
- 작품·실력·선곡에 대한 부정적 평가나 요구

단 아티스트의 외모·나이·인격을 깎는 말은 ㅋㅋ 가 붙어 있어도 insult 입니다.

경계가 헷갈리는 예 (실제 댓글이 아니라 판단 기준을 보여주는 예시입니다):
- `아이고 미친놈아 ㅋㅋㅋ` -> abuse_type=none. 웃기다는 감탄이고 공격이 아닙니다
- `저쪽 가서 우세요 ㅋㅋㅋㅋ` -> abuse_type=none. 영상 속 상황에 맞춘 농담입니다
- `존나 잘하네 ㅋㅋ` -> abuse_type=none. 욕설 형태의 강조어는 모욕이 아닙니다
- `얼굴 보니까 웃기다 ㅋㅋㅋ` -> abuse_type=none. 웃긴 표정에 대한 반응입니다
- `왜 이렇게 늙어 보이냐 ㅋㅋ` -> abuse_type=insult. ㅋㅋ 가 있어도 외모 비하입니다
- `실력이 저것밖에 안 되나` -> abuse_type=none. 실력에 대한 혹평입니다"""


@dataclass(frozen=True)
class CommentAnalysis:
    comment_id: str
    sentiment: str
    category: str
    risk_level: str
    abuse_type: str
    confidence: float
    keywords: list[str]


def _validate_enum(field: str, value: str, allowed: set[str]) -> str:
    if value not in allowed:
        raise RuntimeError(f"허용되지 않은 {field}: {value}")
    return value


def _normalized_abuse_type(item: dict) -> str:
    """아티스트를 향한 공격만 남기고 나머지는 none 으로 눕힌다(ADR-0036).

    프롬프트에서 뺀 유형을 모델이 그대로 내놓는 일이 있다. 거절하면 배치가
    통째로 실패하므로 받아만 두고 none 으로 바꾼다.
    """
    value = item.get("abuse_type")
    if value is None and item.get("category") == "spam":
        return "none"
    if value is None and item.get("risk_level") == "none":
        return "none"
    if value == "criticism":
        return "none"
    value = _validate_enum("abuse_type", value, ABUSE_TYPES)
    return value if value in ATTACK_ABUSE_TYPES else "none"


def _normalized_risk_level(item: dict, abuse_type: str) -> str:
    value = item.get("risk_level")
    if value is None and abuse_type == "none":
        return "none"
    return _validate_enum("risk_level", value, RISK_LEVELS)


def _parse_comment_analyses(
    response: dict, token_to_comment_id: dict[str, str]
) -> list[CommentAnalysis]:
    input_ids = set(token_to_comment_id)
    try:
        raw_items = json.loads(response["message"]["content"])["analyses"]
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("댓글 분석 JSON 형식이 올바르지 않습니다.") from exc

    results = []
    seen_ids = set()
    for item in raw_items:
        comment_id = item.get("comment_id")
        if comment_id not in input_ids:
            raise RuntimeError(f"알 수 없는 comment_id: {comment_id}")
        if comment_id in seen_ids:
            raise RuntimeError(f"중복 comment_id: {comment_id}")
        seen_ids.add(comment_id)
        confidence = float(item.get("confidence", 0))
        if not 0 <= confidence <= 1:
            raise RuntimeError(f"허용되지 않은 confidence: {confidence}")
        keywords = item.get("keywords", [])
        if not isinstance(keywords, list) or not all(
            isinstance(keyword, str) for keyword in keywords
        ):
            raise RuntimeError("keywords는 문자열 배열이어야 합니다.")
        abuse_type = _normalized_abuse_type(item)
        results.append(
            CommentAnalysis(
                comment_id=token_to_comment_id[comment_id],
                sentiment=_validate_enum(
                    "sentiment", item.get("sentiment"), SENTIMENTS
                ),
                category=_validate_enum("category", item.get("category"), CATEGORIES),
                risk_level=_normalized_risk_level(item, abuse_type),
                abuse_type=abuse_type,
                confidence=confidence,
                keywords=[keyword.strip() for keyword in keywords if keyword.strip()][:8],
            )
        )
    if seen_ids != input_ids:
        missing = sorted(input_ids - seen_ids)
        raise RuntimeError(f"분석 결과에서 누락된 comment_id: {missing}")
    return results


def analyze_comment_batch(
    comments: list[tuple[str, str]],
    *,
    base_url: str,
    model: str,
    chatter=chat,
    timeout: int = 120,
    provider: str = "ollama",
) -> list[CommentAnalysis]:
    if not comments:
        return []
    if len(comments) == 1:
        token_to_comment_id = {"item": comments[0][0]}
    else:
        token_to_comment_id = {
            f"item_{index}": comment_id
            for index, (comment_id, _) in enumerate(comments, start=1)
        }
    payload = [
        {"comment_id": token, "text": text[:2000]}
        for token, (_, text) in zip(token_to_comment_id, comments, strict=True)
    ]
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]

    last_error: RuntimeError | None = None
    for _ in range(3):
        try:
            options = {"json_format": True, "timeout": timeout}
            if provider != "ollama":
                options["provider"] = provider
            response = chatter(
                base_url,
                model,
                messages,
                **options,
            )
            return _parse_comment_analyses(response, token_to_comment_id)
        except RuntimeError as exc:
            last_error = exc

    assert last_error is not None
    raise last_error
