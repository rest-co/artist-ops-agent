# ADR-0011: 운영 시각은 KST 기준으로 저장·반환·표시

- 상태: 채택
- 날짜: 확인 필요

## 배경

뉴스의 날짜 범위, 자동 수집 시각, YouTube 집계 시각, 나무위키 확인 시각을 서로 다른 timezone으로 처리하면 같은 실행이 다른 날짜로 해석될 수 있다.

기존 DB timestamp는 저장 당시 timezone 의미가 확정되지 않아 일괄 변환하면 과거 기록을 잘못 바꿀 수 있다.

## 결정

운영 기준 timezone을 `Asia/Seoul`로 정하고, 새로 생성하는 내부 시각과 API·화면 표시를 timezone-aware KST로 처리한다.

나무위키의 `last_checked_at`은 실제 확인 시각으로, `current_snapshot_at`은 현재 snapshot 생성 시각으로 분리한다. 기존 timestamp는 의미가 확정될 때까지 자동 변환하지 않는다.

## 대안

- 모든 값을 UTC naive datetime으로 저장
- 운영 PC의 로컬 시간에 의존
- 기존 timestamp를 일괄 변환
- 기능별로 timezone을 다르게 사용

## 결과

운영자가 보는 날짜 범위와 실행 시각이 일관된다. 과거 timestamp는 일부가 timezone 의미를 잃은 상태로 남을 수 있으므로, 과거 데이터의 의미를 별도 확인해야 한다.
