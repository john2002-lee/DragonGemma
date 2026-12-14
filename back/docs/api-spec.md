# API 명세 — DragonGemma 사주 백엔드

파라미터·응답 필드의 **단일 출처는 `/docs`(OpenAPI)** 다. 이 문서는 경로 목록과, OpenAPI 에
드러나지 않는 규약만 적는다. 분리 전 `SajuStock/back/docs/api-spec.md` 는 주식 경로만 다뤘다.

## 1. 공통

- 기본 경로: `/api/v1` · 헬스체크 `GET /health`
- **브라우저는 이 API 를 직접 부르지 않는다.** 사주 프런트의 BFF(Next 라우트 핸들러·서버
  컴포넌트)가 서버에서 부른다. 그래서 CORS 는 로컬 개발 오리진만 연다.
- 오류는 모두 같은 봉투다: `{"error": {"code": "...", "message": "..."}}`
  (`HTTPException` 도 이 봉투로 바뀐다 — `app/core/exceptions.py`).
- LLM 실패는 오류로 나가지 않는다. 리포트·추가 질문은 규칙 기반 간이 응답으로 내려가고
  응답의 `source` 가 `"fallback"` 이 된다.

### 헤더

| 헤더 | 쓰는 곳 | 뜻 |
|---|---|---|
| `X-Admin-Key` | `/admin/*` 전체 | 관리자 공유 비밀키. 없거나 다르면 401, 서버에 미설정이면 503 |
| `X-Admin-Actor` · `X-Admin-Actor-Email` | `/admin/*` 변경 경로 | 감사 로그에 남는 행위자. 프런트가 세션에서 채운다(서버는 검증하지 않는다) |
| `X-Owner-Key` | `POST /visits/touch` | 방문자 식별자. 프런트가 httpOnly 쿠키에서 옮겨 붙인다 |

## 2. 경로

| 메서드 | 경로 | 요약 |
|---|---|---|
| GET | `/saju/places` | 선택 가능한 출생지 목록 |
| POST | `/saju/chart` | 사주 계산 (+ 응답 계약 유지용 투자 성향 초안 `profile`) |
| GET | `/saju/followup/presets` | 추가 질문 프리셋과 상한 |
| POST | `/saju/followup` | 사주 추가 질문 (동기) |
| POST | `/saju/followup/jobs` · GET `/saju/followup/jobs/{job_id}` | 추가 질문 작업 시작 · 진행 상황 |
| POST | `/saju/report` | AI 사주 리포트 (동기 · **결제가 켜져 있으면 402** — 결제가 꺼진 로컬 예시용) |
| POST | `/saju/report/jobs` · GET `/saju/report/jobs/{job_id}` | 리포트 작업 시작 · 진행 상황 |
| GET | `/saju/payment/config` | 결제 설정 (가격·보관 기간·결제 가능 여부). 하루 한 번 파기 배치를 얹어 돌린다 |
| POST | `/saju/orders` | 유료 리포트 주문 생성 (포트원 모드면 결제창 값 `checkout` 포함) |
| POST | `/saju/payments/confirm` | 결제 확인(`{order_id}` = 포트원 결제 id. 포트원 모드면 서버가 포트원에 조회해 금액·통화·채널 대조, 스텁 모드면 바로 완료) → 접근 토큰 발급, 리포트는 뒤에서 생성 |
| GET | `/saju/reports/{token}` | 구매한 리포트 열기 |
| GET | `/saju/reports/{token}/follow-ups` | 구매한 리포트의 추가 질문 상태 |
| POST | `/saju/shares` · `/saju/shares/from-report` | 결과 공유 링크 발급 (무료 결과 · 구매한 리포트) |
| GET | `/saju/shares/{share_id}` · `/saju/shares/report/{share_id}` | 공유 링크로 보기 (7일) |
| POST | `/talismans/orders` | 부적 주문 생성 (포트원 모드면 `checkout` 포함) |
| POST | `/talismans/payments/confirm` | 부적 결제 확인(사주와 같은 규칙) |
| POST | `/payments/portone/webhook` | 포트원 웹훅(서명 검증 → `Transaction.Paid` 면 위 결제 확인). 포트원 서버가 직접 부른다 |
| GET | `/talismans/orders/{token}` | 구매한 부적 정보 |
| GET | `/talismans/orders/{token}/download` | 원본 다운로드 (결제 후 기간 내 **1회**) |
| POST | `/visits/touch` | 접속 기록 (하루 1회 · 멱등 · 204) |
| GET | `/admin/ops` | 운영 현황 — 배치 실행 기록(`saju_purge`) · AI 토큰 사용량 |
| GET | `/admin/visits` | 접속 통계 |
| GET | `/admin/users` · `/admin/users/{user_id}` | 회원 목록 · 상세 |
| PATCH | `/admin/users/{user_id}/role` | 권한 변경 (마지막 관리자·자기 자신 강등 거부) |
| DELETE | `/admin/users/{user_id}` | 회원 삭제 → `{"deleted": {"users": 1, ...}}` |
| GET | `/admin/audit` | 감사 로그 |

## 3. 분리 전과 달라진 응답

사주·부적·공유·접속 기록 경로의 요청·응답 스키마는 분리 전과 **같다** (OpenAPI 대조).
관리자 응답 셋만 주식 필드를 뺐다.

| 스키마 | 빠진 필드 | 바뀐 필드 |
|---|---|---|
| `OpsSnapshot` | `calendar_covered` · `fundamentals_covered` · `market_cap_covered` · `universe_size` · `last_calendar_batch` · `last_fundamentals_batch` · `advice_*` · `rag_enabled` | `batches` 는 `saju_purge` 하나 |
| `AdminUser` | `watchlist_count` · `has_profile` | — |
| `DeleteResult` | `deleted_watchlist` · `deleted_profiles` | `deleted: {테이블: 행 수}` |

사주 프런트(`front/src/features/common/admin`)는 빠진 필드를 선택 값으로 읽어 해당 칸을 숨긴다.
