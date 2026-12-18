# API 명세

> 실행 중인 서버의 최신 계약은 `/docs`와 `/openapi.json`이 기준이다. 이 문서는 사용 목적과 오류 의미를 보충한다.

## 공통

- Base URL: `http://127.0.0.1:8000`
- Content-Type: `application/json`
- 인증: 없음, 로컬 사용 전제
- 시간: ISO 8601 형식

### `GET /`

정적 대시보드 HTML을 반환한다. OpenAPI schema에는 포함되지 않는다.

## 상태

### `GET /health`

응답 `200`:

```json
{"status": "ok"}
```

## 뉴스 Agent

### `GET /news/overview`

최근 뉴스 수집 실행의 상태·KST 수집 기간·처리 건수·저장 기사를 반환한다. 응답의 `configured`는 네이버 API 자격 증명 설정 여부일 뿐 실제 값을 노출하지 않는다.

`saved_count`와 `summarized_count`는 실행 기록의 카운터가 아니라 **저장된 기사 행을 직접 센 값**이다. 실행 카운터는 "이번 실행에서 한 일"을 세기 때문에, 중단된 실행을 이어서 돌리면 앞서 처리한 건이 빠져 화면 숫자가 실제보다 작아진다. 이 화면은 "이 날짜에 몇 건 있나"를 보여주는 자리라 행을 센다.

`started_at`은 실행이 시작한 시각이다. 화면은 이 값으로 오래 멈춘 `running`을 "중단됨"으로 표시한다.

### `POST /news/run`

전날 KST 00:00부터 실행일 KST 00:00 직전까지의 뉴스를 수동으로 수집한다.

- `200`: 수집 실행 완료
- `503`: 네이버 API 설정 없음
- `502`: 외부 검색·본문 수집·Ollama 처리 실패

## YouTube 콘텐츠 운영 Agent

### `GET /youtube/overview`

현재 ACTIVE 영상과 과거 영상의 통계를 분리해서 반환한다.

주요 응답 필드의 빈 상태 구조 예시:

```json
{
  "configured": true,
  "channel_url": "https://www.youtube.com/@officialartist",
  "active_video": {
    "video_id": "...",
    "title": "...",
    "comment_count": 0,
    "sentiments": {},
    "categories": {},
    "keywords": [],
    "recent_comments": []
  },
  "historical_videos": [
    {
      "video_id": "...",
      "new_comment_count": 0,
      "view_delta": null,
      "comment_delta": null,
      "activity_signal": "insufficient_data"
    }
  ],
  "flagged_authors": [],
  "runs": []
}
```

`format_overviews`는 같은 통계를 `video`·`shorts`로 나눠서 담는다. 각 항목의 `last_collected_at`은 그 유형의 대표 영상에서 **댓글을 마지막으로 수집한 시각**(`last_comment_collected_at`)이고, 화면은 이 값을 "언제 기준 분석인가"로 표시한다.

`activity_signal`은 역주행 확정값이 아니다.

- `insufficient_data`: 비교 스냅샷 부족
- `normal`: 공개 조회수·댓글 수 증가 없음
- `watch`: 둘 중 하나가 증가
- `rising`: 조회수와 댓글 수가 함께 증가

### `POST /youtube/run/active`

최신 공개 업로드를 ACTIVE 영상으로 지정하고 새 댓글을 `comment_id`로 중복 제거한 뒤 Ollama로 분석한다. 새 영상이 발견되면 이전 ACTIVE 영상은 CLOSED로 전환한다.

### `POST /youtube/run/historical`

채널 전체 최신 댓글에서 ACTIVE 영상 댓글을 제외하고 과거 영상의 새 댓글과 공개 통계 스냅샷을 저장한다.

### `POST /youtube/run/active/{video_format}`

일반 영상과 Shorts를 나눠서 실행한다. `video_format`은 `video` 또는 `shorts`다. 운영 관점에서 확인하고 싶은 대상이 다르기 때문에 한쪽만 다시 모을 수 있어야 한다.

- `422`: `video_format`이 `video`/`shorts`가 아님

### `POST /youtube/run/historical/{video_format}`

과거 영상 수집을 형식별로 실행한다. 값 범위와 오류는 위와 같다.

수동 실행 공통 오류:

- `503`: YouTube API 키 또는 채널 URL 설정 없음
- `502`: YouTube Data API 또는 Ollama 처리 실패

API 키는 응답과 실행 로그에 포함하지 않는다. 반복 악성행동 계정은 공개 `authorChannelId` 기준 후보이며 실제 신원을 뜻하지 않는다.

## 문서

### `POST /wiki/documents`

문서를 등록한다.

```json
{
  "name": "A아티스트",
  "url": "https://namu.wiki/w/...",
  "enabled": true
}
```

- `201`: 등록 성공
- `409`: 같은 문서명 또는 URL 존재
- `422`: URL 또는 요청 형식 오류

### `GET /wiki/documents`

등록 문서를 ID 순으로 반환한다.

### `GET /wiki/overview/{document_id}`

루트와 깊이 1 자식의 문서 트리, 변경 통계, 최신 변경을 반환한다.

주요 필드:

```json
{
  "document": {"id": 1, "name": "A아티스트", "url": "...", "enabled": true},
  "status": "monitoring",
  "document_tree": {
    "id": 1,
    "name": "A아티스트",
    "sections": ["개요"],
    "children": [
      {"id": 2, "name": "A아티스트/논란 및 사건 사고", "sections": ["1. 개요"]}
    ]
  },
  "summary_sections": [
    {"section": "개요", "content": "루트 문서의 앞쪽 내용 일부"}
  ],
  "change_count": 0,
  "important_change_count": 0,
  "latest_change": null
}
```

- `404`: 등록 문서 없음

### `POST /wiki/check/{document_id}`

원문을 다시 수집하고 변경을 비교한다. 루트 문서라면 명시적으로 연결된 상세 문서를 최대 5개까지 함께 처리한다.

`status` 값:

- `baseline_created`: 최초 기준 생성
- `unchanged`: 동일 해시
- `changed`: 새 스냅샷과 변경 생성

현재 `WikiCheckOut` 응답 모델은 루트 처리 결과만 노출하고 내부 `linked_documents` 처리 결과는 응답에서 제외한다.

- `404`: 등록 문서 없음
- `502`: 수집 실패

### `POST /wiki/import/{document_id}`

자동 수집 대신 문단 스냅샷을 수동 입력한다.

```json
{
  "sections": {
    "개요": "본문",
    "활동": "본문"
  }
}
```

- `422`: 유효한 문단 없음

## 변경

### `GET /wiki/changes?document_id={id}`

변경을 최신순으로 반환한다. 필터를 생략하면 전체 문서 변경을 조회한다.

```json
{
  "id": 1,
  "document_id": 2,
  "document_name": "A아티스트/논란 및 사건 사고",
  "detected_at": "2026-08-03T00:00:00",
  "changes": [],
  "summary": "...",
  "importance": "high",
  "category": "controversy",
  "reason": "...",
  "needs_review": true,
  "review_items": [],
  "llm_status": "completed"
}
```

## 직접 RAG 질문

### `POST /wiki/ask`

```json
{
  "document_id": 1,
  "question": "이 문서에 군 복무 내용 있어?"
}
```

응답 주요 필드:

```json
{
  "found": true,
  "answer": "...",
  "sources": [
    {
      "document_id": 1,
      "document_name": "A아티스트",
      "snapshot_id": 2,
      "section": "7. 여담 [편집]",
      "content": "...",
      "collected_at": "...",
      "score": 0.82
    }
  ]
}
```

- `422`: 빈 질문
- `502`: 문서·스냅샷·임베딩·Ollama 오류 및 timeout

## Agent 채팅

### `POST /api/agent/loop`

도구를 여러 번 부르는 경로. 질문을 가리지 않고 **항상** 루프를 돈다(ADR-0029).
요청 형식은 `/api/agent/chat` 과 같다.

화면은 이 경로를 직접 쓰지 않는다. `/api/agent/chat`이 교차 질문만 골라
루프로 넘긴다(ADR-0032). 이 경로는 루프만 따로 재거나 시험할 때 쓴다.

응답에 진행 정보가 더 붙는다.

```json
{
  "conversation_id": "uuid",
  "answer": "...",
  "sources": [],
  "tool_name": "get_youtube_reaction",
  "tools_used": ["search_news", "get_youtube_reaction"],
  "steps": 3
}
```

근거를 못 모은 채 단계를 다 쓰면 `exhausted: true` 가 붙는다.

- `422`: 빈 메시지
- `502`: 모델 호출 실패

### `POST /api/agent/chat`

화면의 대화 창이 쓰는 유일한 입구다. 질문을 보고 뉴스·YouTube·나무위키 중
어디서 찾을지 고른다(ADR-0003, ADR-0020).

**영역 marker가 둘 이상 걸리면 루프를 돈다**(ADR-0032). `뉴스에 많이 나온 주제가
유튜브 반응도 좋았어?` 처럼 두 영역을 엮는 질문이다. 이때 응답의 `area`는
`loop`이고 `/api/agent/loop`과 같은 `tools_used`·`steps`가 함께 붙는다. 하나만
걸리면 규칙 경로로 가고 그 필드는 없다. 교차 질문은 모델을 여러 번 부르므로
느리다.

```json
{
  "conversation_id": null,
  "message": "논란 같은 건 어떤 것이 있었어?",
  "context": {
    "page": "wiki",
    "document_id": 1
  }
}
```

응답:

```json
{
  "conversation_id": "uuid",
  "answer": "...",
  "sources": [],
  "tool_name": "search_wiki_document",
  "area": "wiki"
}
```

`conversation_id`를 같이 보내면 직전 3턴을 읽어 질문을 다시 쓴다(ADR-0031).
후속 질문이 그대로는 검색되지 않기 때문이다 — 검색어는 사용자 문장 그대로
쓰인다. 다시 쓴 문장은 응답에 `question`으로 붙는다. **바뀌었을 때만 붙는다.**

```json
{
  "conversation_id": "uuid",
  "question": "A아티스트이 Sparkle을 언제 불렀어?",
  "answer": "...",
  "area": "wiki"
}
```

`conversation_id`를 빼면 매번 첫 질문으로 처리된다. 저장과 화면에는 사용자가
쓴 원문이 남는다. 재작성은 보조 단계이므로, 모델 호출이 실패하면 원문으로
검색하고 `question`은 붙지 않는다.

사용자 메시지는 Tool 실행 전에 저장된다. Tool 실행이 실패하면 assistant 실패 메시지는 현재 DB에 저장되지 않는다.

- `422`: 빈 메시지 또는 1000자 초과
- `502`: 수집, RAG 또는 모델 오류

예전의 `POST /chat`, `GET /chat/history`는 2026-09-21에 지웠다. 화면이 쓰지
않았고, 위키 질문은 이 입구가 같은 `run_agent_chat`으로 처리한다. 대화 기록은
여전히 `chat_messages` 테이블에 쌓인다.
