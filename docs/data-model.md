# 데이터 모델과 ERD

## 1. ERD

```mermaid
erDiagram
    WIKI_DOCUMENTS ||--o{ WIKI_SNAPSHOTS : has
    WIKI_DOCUMENTS ||--o{ WIKI_CHANGES : has
    WIKI_DOCUMENTS ||--o{ WIKI_CHUNKS : owns
    WIKI_DOCUMENTS ||--o{ CHAT_MESSAGES : context
    WIKI_DOCUMENTS ||--o{ WIKI_DOCUMENT_LINKS : parent
    WIKI_DOCUMENTS ||--o{ WIKI_DOCUMENT_LINKS : child
    WIKI_SNAPSHOTS ||--o{ WIKI_CHUNKS : indexed_as
    WIKI_SNAPSHOTS ||--o{ WIKI_CHANGES : previous_current

    WIKI_DOCUMENTS {
        int id PK
        string name UK
        text url UK
        bool enabled
        datetime created_at
        datetime last_checked_at
    }
    WIKI_DOCUMENT_LINKS {
        int id PK
        int parent_document_id FK
        int child_document_id FK
        int depth
        datetime created_at
    }
    WIKI_SNAPSHOTS {
        int id PK
        int document_id FK
        datetime collected_at
        string content_hash
        text sections_json
        text normalized_content
    }
    WIKI_CHANGES {
        int id PK
        int document_id FK
        int previous_snapshot_id FK
        int current_snapshot_id FK
        datetime detected_at
        text changes_json
        text summary
        string importance
        string category
        text reason
        text review_items_json
        bool needs_review
        string llm_status
    }
    WIKI_CHUNKS {
        int id PK
        int document_id FK
        int snapshot_id FK
        string section
        text content
        int chunk_index
        text embedding_json
        string embedding_model
        datetime created_at
    }
    CHAT_MESSAGES {
        int id PK
        string conversation_id
        int document_id FK
        string role
        text content
        text sources_json
        string tool_name
        datetime created_at
    }
```

## 2. 테이블 책임

### `wiki_documents`

감시 및 검색의 기본 단위다. 루트와 하위 문서를 같은 테이블에 독립 행으로 저장한다. `name`과 `url`은 각각 유일해야 한다.

### `wiki_document_links`

부모와 직접 연결된 자식 관계를 저장한다. `(parent_document_id, child_document_id)`에 유일 제약이 있고 현재 서비스는 `depth=1`만 생성한다.

### `wiki_snapshots`

특정 시점의 정규화 문서다. `sections_json`은 문단 제목→본문, `normalized_content`는 해시·검토용 통합 텍스트다. 동일 해시는 새 스냅샷을 만들지 않는다.

### `wiki_changes`

이전·현재 스냅샷 사이의 문단별 차이와 LLM 분석을 저장한다. `llm_status=unavailable`일 때는 규칙 기반 fallback 결과다.

### `wiki_chunks`

RAG 검색 단위다. 스냅샷별 `chunk_index`가 유일하며 임베딩 벡터는 JSON 문자열로 저장한다. 별도 벡터 DB 없이 Python에서 코사인 유사도를 계산한다.

### `chat_messages`

대화 메시지, 화면 문서 컨텍스트, 사용 근거, 실행 Tool을 저장한다. conversation 테이블은 없고 `conversation_id` 문자열로 그룹화한다.

### `youtube_videos`

YouTube 공개 영상의 제목·게시 시각·썸네일·공개 통계와 `active` 또는 `closed` 모니터링 상태를 저장한다. ACTIVE 영상 통계와 과거 영상 통계는 쿼리와 화면에서 분리한다.

### `youtube_video_metrics`

영상 확인 시점의 공개 조회수와 댓글 수를 스냅샷으로 보존한다. 최근 두 스냅샷의 변화량은 활동 증가 신호의 근거이며 역주행 확정값이 아니다.

### `youtube_comments`

최상위 댓글 원문, 영상 ID, 공개 작성자 ID, 감정·반응 유형·위험도·키워드 분석을 저장한다. `comment_id`는 유일하며 재수집 시 중복 저장하지 않는다.

### `youtube_comment_authors`

공개 `authorChannelId`별 댓글 수와 악성행동 의심 건수를 누적한다. 표시 이름은 변경될 수 있으므로 식별 기준으로 사용하지 않는다. 실제 사람의 신원이나 다른 계정과의 동일인 여부는 추정하지 않는다.

### `youtube_collection_runs`

`active` 또는 `historical` 수집의 시작·종료·처리 건수·실패 원인을 저장한다. 외부 오류를 댓글 부재로 바꾸지 않는다.

## 3. 주요 불변 조건

- 문서명과 URL은 중복될 수 없다.
- 부모–자식 조합은 중복될 수 없다.
- 스냅샷의 청크 위치는 중복될 수 없다.
- 하위 문서는 독립 스냅샷을 가진다.
- 루트 RAG 검색은 직접 연결된 자식까지만 포함한다.
- 변경은 반드시 이전·현재 스냅샷을 참조한다.
- YouTube 댓글 ID는 중복될 수 없다.
- 공개 작성자 ID는 같은 수집 배치에서도 하나의 작성자 행으로 합쳐야 한다.
- ACTIVE 영상과 과거 영상의 댓글 통계는 섞지 않는다.

## 4. 현재 마이그레이션 전략

앱 시작 시 `Base.metadata.create_all(engine)`을 실행한다. 새 테이블 생성은 가능하지만 기존 테이블 컬럼 변경은 자동 적용되지 않는다. 현재 Alembic이 없으므로 스키마 변경 전 백업과 수동 마이그레이션이 필요하다.

## 5. 트랜잭션 경계

현재 `save_and_compare()`와 `sync_detail_links()`는 각각 commit하고, 그 뒤 자식 문서를 순차 수집한다. 따라서 자식 하나가 실패해 요청이 502가 되더라도 루트 스냅샷과 앞서 저장한 링크·자식 데이터는 남을 수 있다. 이 동작은 전체 원자성보다 부분 진행을 택한 명시적 설계가 아니라 현재 구현상의 특성이며, 향후 작업 단위 상태와 부분 실패 응답으로 표현해야 한다.

YouTube 수집은 실행 이력을 먼저 `running`으로 commit한 뒤 영상·댓글·작성자·분석 결과를 하나의 후속 트랜잭션으로 저장한다. 후속 단계가 실패하면 수집 데이터는 rollback되고 실행 이력만 `failed`와 오류 메시지로 남는다.
