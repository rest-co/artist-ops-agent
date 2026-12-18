# 설계 결정 기록 (ADR)

이 폴더는 "왜 그렇게 만들었는지"를 결정 하나당 한 파일로 남긴다. 코드는 결과만
보여주기 때문에, 검토했지만 고르지 않은 대안과 감수하기로 한 단점은 여기에만
남는다.

각 문서는 네 조각으로 쓴다.

```text
배경   무슨 문제가 있었나
결정   그래서 무엇으로 했나
대안   검토했지만 안 고른 것들
결과   무엇이 좋아졌고 무엇을 감수하는가
```

## 번호는 순서가 아니다

번호는 겹치지 않는 식별자일 뿐이고, **시간 순서는 각 문서의 `날짜` 필드가
담당한다.** 나중에 발견한 옛 결정을 기록할 때도 번호는 뒤에 붙고 날짜만
과거로 적는다. 이미 다른 문서와 커밋 메시지가 번호로 서로를 참조하고 있어
중간에 끼워 넣으면 그 참조가 전부 깨지기 때문이다.

읽을 때는 아래 날짜순 목록을 따라가면 된다.

## 날짜순

| 날짜 | 번호 | 결정 | 한 줄 |
|---|---|---|---|
| 2026-08-02 | [0001](0001-local-ollama.md) | 로컬 Ollama 사용 | 비용과 데이터 전송을 줄인다 |
| 2026-08-02 | [0002](0002-sqlite-json-hybrid-search.md) | 벡터 DB 없이 SQLite | 규모가 작아 별도 DB가 손해다 |
| 2026-08-02 | [0003](0003-deterministic-tool-routing.md) | 명시적 의도는 규칙 라우팅 | 모델에 맡기니 101초가 걸렸다 |
| 2026-08-02 | [0005](0005-preserve-failure-semantics.md) | 근거 없음과 장애를 구분 | timeout을 "없음"으로 위장하지 않는다 |
| 2026-08-03 | [0004](0004-depth-one-linked-documents.md) | 연결 문서는 깊이 1까지 | 링크를 다 따라가면 끝이 없다 |
| 2026-08-20 | [0006](0006-count-queries-for-coverage-questions.md) | 수집 여부는 세서 답한다 | 찾을 질문과 셀 질문은 다르다 |
| 2026-08-20 | [0007](0007-llm-news-grouping.md) | 그룹화는 LLM, 규칙은 안전망 | 조건이 바뀌면 판단도 바뀐다 |
| 확인 필요 | [0008](0008-single-collection-execution.md) | 수집 작업 단일 실행 | 외부 API·DB·LLM 충돌을 줄인다 |
| 확인 필요 | [0009](0009-recover-interrupted-runs-as-failed.md) | 중단 실행은 실패 처리 | 재시작 후 오인을 막는다 |
| 확인 필요 | [0010](0010-separate-youtube-scopes-and-formats.md) | YouTube 범위·형식 분리 | 현재·과거와 Shorts를 섞지 않는다 |
| 확인 필요 | [0011](0011-kst-operational-timestamps.md) | 운영 시각 KST 통일 | 날짜 경계를 고정한다 |
| 확인 필요 | [0012](0012-preserve-youtube-review-source-data.md) | 원본과 검토 상태 보존 | 후보 제외가 원본 삭제가 되지 않게 한다 |
| 확인 필요 | [0013](0013-docker-host-ollama-endpoint.md) | Docker에서 호스트 Ollama 사용 | 별도 LLM 컨테이너를 만들지 않는다 |
| 확인 필요 | [0014](0014-sqlite-initialize-and-migrate-separately.md) | SQLite 초기화·보정 분리 | 빈 DB와 기존 DB를 모두 시작한다 |
| 확인 필요 | [0015](0015-session-cookie-not-persistent.md) | 관리자 cookie 비영속 | 브라우저 종료 후 재인증한다 |
| 확인 필요 | [0016](0016-read-only-by-default-admin-writes.md) | 읽기 전용 기본 | 상태 변경은 관리자만 수행한다 |
| 2026-08-20 | [0017](0017-windows-task-scheduler-for-timed-collection.md) | Windows scheduler가 시각 책임 | Modern Standby 누락을 보완한다 |
| 2026-08-20 | [0018](0018-email-news-delivery-is-separate-from-collection.md) | 메일 발송을 수집과 분리 | SMTP 실패가 수집 실패가 되지 않게 한다 |
| 2026-08-20 | [0019](0019-reprocess-incomplete-news-runs.md) | 불완전 뉴스 실행 재처리 | 완료된 처리를 다시 하지 않는다 |
| 2026-08-20 | [0020](0020-route-ambiguous-agent-questions-before-news-search.md) | 애매한 질문을 뉴스로 단정하지 않음 | 영역 오분류를 줄인다 |
| 확인 필요 | [0021](0021-robots-policy-remains-explicit-configuration.md) | robots 정책은 설정으로 명시 | 미확정 정책을 코드에 숨기지 않는다 |
| 확인 필요 | [0022](0022-ollama-and-oauth-openai-compatible-provider.md) | Ollama 기본·OAuth GPT 선택 | 로컬 모델과 외부 provider를 전환한다 |
| 확인 필요 | [0023](0023-private-operations-with-docker-and-tailscale.md) | Docker·Tailscale 사설 운영 | 공개 reverse proxy를 기본값으로 만들지 않는다 |
| 확인 필요 | [0024](0024-separate-operational-database-volume.md) | 운영 DB와 개발 DB 분리 | 새 volume에서 독립 시작한다 |
| 확인 필요 | [0025](0025-role-specific-llm-models-and-timeouts.md) | 역할별 모델·timeout | 작업별 자원과 장애 의미를 분리한다 |
| 2026-09-05 | [0026](0026-retry-transient-llm-failures.md) | 일시적 LLM 실패는 재시도 | 중계 구간의 흔들림은 장애가 아니다 |
| 2026-09-21 | [0027](0027-serialize-collection-outside-the-process.md) | 수집 직렬화는 프로세스 밖 잠금으로 | 밀린 작업이 한꺼번에 깨어나도 하나씩 쓴다 |
| 2026-10-01 | [0028](0028-one-article-failure-is-not-a-collection-failure.md) | 기사 한 건의 실패는 수집 실패가 아니다 | 매체 한 곳이 흔들려도 그날 수집을 끝낸다 |
| 2026-10-30 | [0029](0029-json-action-protocol-for-the-agent-loop.md) | 루프는 JSON 행동으로 주고받는다 | 10-31 정정: 도구 호출은 된다. 유지 이유가 바뀌었다 |
| 2026-11-11 | [0030](0030-keep-selector-based-article-body-extraction.md) | 본문은 선택자 추출을 유지 | RSS와 전체 마크다운을 측정하고 고르지 않았다 |
| 2026-11-27 | [0031](0031-rewrite-the-question-instead-of-passing-chat-history.md) | 멀티턴은 질문을 다시 써서 한다 | 검색어가 사용자 문장 그대로여서 기록만 붙이면 반쪽이다 |
| 2026-11-29 | [0032](0032-route-cross-area-questions-to-the-loop.md) | 두 영역을 함께 묻는 질문은 규칙으로 루프에 보낸다 | 루프를 만들어 놓고 화면에서 쓰지 않았다 |
| 2026-12-03 | [0033](0033-abusive-comment-means-aimed-at-the-artist.md) | 악성 댓글은 "아티스트를 향한" 모욕·괴롭힘·협박만이다 | 기준이 없어 농담과 자기 고통 호소까지 악성으로 올라왔다 |
| 2026-12-14 | [0034](0034-operations-screens-use-a-tool-frame-not-a-landing-frame.md) | 운영 화면은 랜딩 골격이 아니라 도구 골격으로 | 매일 쓰는 화면에 방문자용 소개 틀을 씌우고 있었다 |
| 2026-12-14 | [0035](0035-only-attacks-on-the-artist-count-as-abuse.md) | "악성 의심"은 아티스트를 향한 공격만 센다 | 스팸과 옛 기준 라벨이 사람을 악성 후보로 올리고 있었다 |
| 2026-12-15 | [0036](0036-classify-only-attacks-on-the-artist.md) | 악성은 아티스트를 향한 공격만 분류한다 | 쓰지 않는 유형 셋을 프롬프트가 계속 떠안고 있었다 |
| 2026-12-17 | [0037](0037-news-vectors-live-in-app-db.md) | 뉴스 벡터를 app.db 안에 둔다 | 원본과 파생 벡터가 다른 DB 에 있어 48건이 조용히 어긋났다 |

## 이어지는 결정들

몇 개는 한 줄기로 읽힌다.

**무엇을 모델에 맡길 것인가** — 0003에서 라우팅을 규칙으로 옮겼고, 0007에서
그룹화는 반대로 모델에 돌려줬다. 0007의 결론은 "규칙이 낫다"가 아니라 "지금
쓸 수 있는 모델에 따라 선이 움직인다"이다.

**없음을 어떻게 말할 것인가** — 0005에서 데이터 부재와 시스템 장애를 나눴고,
0006에서 데이터 부재와 검색 실패를 나눴다. 같은 문장으로 뭉뚱그리면 사용자가
잘못 판단한다는 문제의식이 같다.

**원본과 파생물을 어디에 둘 것인가** — 0002에서 위키 벡터를 SQLite 안에 두기로
했고, 뉴스만 chromadb 로 갈라져 있었다. 0037에서 뉴스를 같은 자리로 옮겼다.
벡터는 기사에서 다시 만들 수 있는 파생물인데 원본과 다른 DB 에 있었고, 그래서
둘이 어긋난 것을 아무도 보지 못했다. 48건이 `app.db` 에 있으면서 검색에는 없는
상태로 남아 있었다.

**무엇을 악성으로 셀 것인가** — 0033에서 프롬프트의 기준을 정했고, 0035에서
그 기준을 쓰는 게이트와 이미 쌓인 라벨을 정리했다. 기준을 고쳐도 화면이 그대로인
이유가 둘 다 여기 있었다. 0036에서는 집계만이 아니라 분류 자체를 공격으로
좁혔다. 0035가 "라벨은 남긴다"고 한 판단을 한 달도 아니고 하루 만에 뒤집은
셈인데, 라벨을 다시 매겨 보고 나서야 남은 것이 7건뿐임을 알았기 때문이다.

## 아직 기록이 없는 것

- robots.txt 판정 로직. 구현은 했지만 꺼둔 상태이며 켤지 미정
