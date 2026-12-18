# Agent·RAG 흐름

## 1. 채팅 전체 흐름

```mermaid
sequenceDiagram
    actor User
    participant UI as Dashboard
    participant API as POST /api/agent/chat
    participant Agent as Wiki Agent
    participant Tool as Selected Tool
    participant DB as SQLite
    participant Ollama

    User->>UI: 자연어 질문
    UI->>API: message + conversation_id + page context
    API->>DB: user 메시지 저장
    API->>Agent: run_agent_chat
    Agent->>Agent: 명시적 의도 규칙 확인
    alt 규칙이 명확함
        Agent->>Tool: Tool 직접 선택
    else 애매한 요청
        Agent->>Ollama: Function Calling
        Ollama-->>Agent: tool_calls
        Agent->>Agent: 화면 document_id로 인자 덮어쓰기
        Agent->>Tool: Tool 실행
    end
    Tool-->>Agent: answer + sources
    Agent-->>API: 결과
    API->>DB: assistant 메시지·근거·Tool 저장
    API-->>UI: answer + sources + area
```

## 2. Tool 선택

| Tool | 목적 | 명시적 라우팅 예 |
|---|---|---|
| `search_wiki_document` | 저장 문서 내용 검색 | 논란, 학력, 군 복무, 콘서트, 문서 내용 |
| `get_latest_wiki_changes` | 저장된 최근 변경 조회 | 최근 변경, 바뀐 내용 |
| `check_wiki_changes` | 원문 즉시 재수집 | 지금 다시 확인, 재확인 |
| `analyze_wiki_change` | 최근 변경 중요도 설명 | 이 변경이 중요해?, 검토 필요? |

규칙에 없는 애매한 요청만 `qwen3:4b` Function Calling을 사용한다. Tool이 생성한 `document_id`는 현재 화면 컨텍스트의 ID로 강제 교체한다.

## 3. RAG 검색 흐름

```mermaid
flowchart TD
    Q[질문 + document_id] --> D{문서 존재?}
    D -- 아니오 --> E1[WikiRagError]
    D -- 예 --> F[루트 + 깊이 1 자식 ID 조회]
    F --> S[각 문서 최신 스냅샷 조회]
    S --> I{청크 색인 존재?}
    I -- 아니오 --> C[문단별 최대 700자 청킹]
    C --> EM[Ollama /api/embed]
    EM --> SAVE[wiki_chunks 저장]
    I -- 예 --> QE[질문 임베딩]
    SAVE --> QE
    QE --> HS[하이브리드 검색]
    HS --> TOP[상위 K=5]
    TOP --> G{검색 결과 존재?}
    G -- 아니오 --> NF[고정 근거 없음 응답]
    G -- 예 --> LLM[근거 전용 JSON 답변 생성]
    LLM --> V{found + 유효 인용?}
    V -- 아니오 --> NF
    V -- 예 --> A[인용된 source만 반환]
```

### 점수

```text
score = 0.7 × max(0, cosine_similarity)
      + 0.3 × keyword_similarity
```

검색 후보에는 `document_id`, `document_name`, `snapshot_id`, `section`, `content`, `collected_at`이 포함된다.

## 4. 연결 문서 수집 흐름

```mermaid
flowchart TD
    ROOT[루트 문서 HTML] --> PARSE[문단·상세 링크 파싱]
    PARSE --> FILTER{상세 내용 문맥 + 동일 호스트 + /w/?}
    FILTER -- 아니오 --> IGNORE[무시]
    FILTER -- 예 --> DEDUP[fragment 제거·URL 중복 제거]
    DEDUP --> LIMIT[앞에서 최대 5개]
    LIMIT --> DOC[WikiDocument 등록/재사용]
    DOC --> LINK[WikiDocumentLink depth=1]
    LINK --> FETCH[자식 문서 수집]
    FETCH --> SNAP[독립 스냅샷 저장]
    SNAP --> STOP[자식 링크는 추적하지 않음]
```

`check_document`는 대상 문서가 이미 다른 문서의 자식이면 상세 링크 동기화를 수행하지 않는다. 이 조건이 깊이 1을 보장한다.

## 5. 답변 안전장치

1. 검색 source가 없으면 LLM을 호출하지 않는다.
2. 생성 모델은 `found`, `answer`, `source_indexes` JSON만 반환해야 한다.
3. 인용 번호가 실제 검색 결과 범위 안인지 검증한다.
4. 답변은 있지만 인용이 없으면 근거 없음으로 처리한다.
5. Ollama `RuntimeError`는 전파하여 데이터 부재로 위장하지 않는다.
6. JSON 형식 오류는 안전하게 근거 없음으로 처리한다. 현재 이 정책은 모델 형식 실패와 진짜 내용 부재를 같은 응답으로 만들 수 있어 개선 후보로 기록한다.
