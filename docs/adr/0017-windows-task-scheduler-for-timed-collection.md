# ADR-0017: 정확한 수집 시각은 Windows 작업 스케줄러가 책임짐

- 상태: 채택
- 날짜: 2026-08-20

## 배경

컨테이너 내부 APScheduler는 프로세스와 VM이 계속 실행 중이라는 전제가 필요하다. 운영 PC가 Windows Modern Standby에 들어가면 VM의 실제 가동 시간이 멈추고, 예약 시각을 지나도 내부 scheduler가 깨어나지 못해 작업을 건너뛸 수 있었다.

## 결정

정확한 시각에 수집을 시작하는 책임을 컨테이너 내부 scheduler에서 Windows 작업 스케줄러로 옮긴다.

Windows 작업에는 다음을 설정한다.

- 작업 실행을 위해 절전 모드 해제
- 예약 시각을 놓치면 가능한 한 빨리 실행
- 전원 관리에서 절전 해제 타이머 허용

PowerShell wrapper가 실행 전 Docker Desktop, WSL, OAuth 프록시 상태를 준비한다. 앱 내부 scheduler는 이 운영 경로에서 기본적으로 끈다.

## 대안

- APScheduler만 계속 사용
- Windows 절전 기능을 모두 끄기
- 별도 상시 운영 서버 사용
- 외부 managed scheduler 사용

## 결과

PC가 저전력 대기 후 복귀해도 놓친 작업을 가능한 한 빨리 실행할 수 있다. 단, 로그아웃 상태에서는 Docker Desktop이 실행되지 않아 작업이 실패할 수 있고, 저전력 대기 중에는 화면에 접속할 수 없다.
