# DragonGemma 사주 백엔드

FastAPI · 비동기 · Pydantic v2. 사주 계산 엔진 · AI 사주 리포트(유료) · 결과 공유 링크 ·
디지털 부적 판매 · 관리자(회원·감사 로그·접속 통계·운영 현황)를 서비스한다.
프런트는 같은 저장소의 `front/`(dragongemma.com)이다.

2026-11-16 에 `SajuStock/back`(사주 + 주식)에서 사주 부분을 떼어 왔다. 폴더 구조와 계층
규칙은 그대로이고, DB 도 **사주 전용으로 갈랐다** (아래 "DB").

## 빠른 시작

```bash
uv sync --all-groups
cp .env.example .env          # DATABASE_URL · GEMINI_API_KEY 등 채우기
uv run alembic upgrade head   # 빈 사주 DB 에 스키마 생성
uv run fastapi dev --port 8001
```

진입점은 `pyproject.toml`의 `[tool.fastapi] entrypoint = "main:app"`로 고정돼 있다.
루트 `main.py`는 `app/main.py`의 앱을 재노출하기만 한다.

- API 문서: http://127.0.0.1:8001/docs
- 헬스체크: http://127.0.0.1:8001/health

⚠ 셸에 빈 `GEMINI_API_KEY`·이미지 모델 `GEMINI_MODEL` 이 들어 있으면 `.env` 를 덮는다.
그때는 `env -u GEMINI_API_KEY -u GEMINI_MODEL uv run fastapi dev --port 8001` 로 띄운다.
기동 로그의 `model=` 한 줄로 어느 쪽이 이겼는지 확인한다.

```bash
uv run pytest                                  # 테스트 (TEST_DATABASE_URL 필요)
TEST_DATABASE_URL= SKIP_DB_TESTS=1 uv run pytest -q   # DB 없이 도는 것만
uv run ruff check .                            # 린트
uv run python -m scripts.verify_llm            # LLM 라이브 확인
```

## 엔드포인트

`/docs` 가 단일 출처다. 경로 목록과 화면 대응은 [`docs/api-spec.md`](docs/api-spec.md).

| 묶음 | 경로 | 비고 |
|---|---|---|
| 사주 (무료) | `/api/v1/saju/places` · `/saju/chart` · `/saju/followup*` · `/saju/report*` | 아무것도 저장하지 않는다 |
| 사주 (유료) | `/saju/payment/config` · `/saju/orders` · `/saju/payments/confirm` · `/saju/reports/{token}*` | 결제 확인 뒤에만 저장 |
| 공유 | `/saju/shares*` | 여덟 글자 + 무료 요약을 7일 |
| 부적 | `/api/v1/talismans/*` | 결제 확인된 토큰으로 원본 1회 다운로드 |
| 결제 웹훅 | `POST /api/v1/payments/portone/webhook` | 포트원이 직접 부른다 · 헤더 서명 |
| 접속 기록 | `POST /api/v1/visits/touch` | 하루 1회 · 멱등 |
| 관리자 | `/api/v1/admin/*` | 전체가 `X-Admin-Key` 로 잠긴다 |

오류 응답은 모두 같은 형태다:

```json
{ "error": { "code": "http_400", "message": "..." } }
```

## 계층 구조

```
app/
├── api/           라우팅 전용 — 파라미터 수신 + 서비스 호출
├── services/      비즈니스 로직 · 결제 · 리포트 작업 · 파기 배치
├── repositories/  DB 접근 (SQL은 여기서만 작성)
├── integrations/  외부 시스템 어댑터 (llm.py · amplitude · saju 엔진 어댑터)
├── domain/        순수 도메인 로직 (사주 엔진 · 보관 기간 · 부적 카탈로그)
├── models/        SQLAlchemy ORM
├── schemas/       Pydantic v2 — API 계약 겸 계층 간 데이터 계약
├── core/          설정 · DB 엔진 · 예외 · 로깅
└── utils/         순수 유틸
```

의존 방향은 위에서 아래로만 흐른다. `domain`은 앱 내부의 다른 계층을 import 하지 않아
네트워크·DB 없이 단위 테스트할 수 있다(`tests/test_saju_engine.py`).

## DB

**사주 전용 Supabase 프로젝트**를 쓴다. 사주 프런트의 `AUTH_DATABASE_URL` 과 같은 DB 여야
한다 — NextAuth 가 쓰는 `users` 를 관리자 API 가 읽는다.

스키마는 alembic 이 관리하고 리비전은 `0001_baseline` 하나다 (분리 전 사슬의 최종 상태 중
사주가 쓰는 테이블만 옮겼다 — 그 리비전 머리말 참고).

```bash
uv run alembic upgrade head
uv run alembic check          # 모델과 DB 가 어긋났는지 (drift 0 이 기준선)
```

`DB_CREATE_ALL_ON_STARTUP`의 코드 기본값은 `false`다. `true`로 켜더라도 `alembic_version`이
있는 DB에서는 기동을 거부한다.

### 옛 공용 DB 에서 데이터 옮기기

```bash
DATABASE_URL=<새 DB> uv run alembic upgrade head
uv run python -m scripts.migrate_from_sajustock --source-url <옛 DB> --target-url <새 DB>            # 모의 실행
uv run python -m scripts.migrate_from_sajustock --source-url <옛 DB> --target-url <새 DB> --execute  # 실제 이전
```

회원·계정·세션·감사 로그·사주 주문/리포트/추가 질문/공유·부적 주문/원본·파기 배치 기록을
옮긴다. 접속 기록과 토큰 사용량은 사이트 구분 컬럼이 없어 옮기지 않는다(새 DB 에서 0 부터).
접근 토큰이 주문 id 에서 파생되므로 **`SAJU_ACCESS_TOKEN_SECRET` 은 옛 백엔드와 같은 값**이어야
이전한 리포트·부적 링크가 계속 열린다.

### 전환 순서 (운영)

이전 스크립트는 **한 번만** 돈다(대상이 비어 있지 않으면 거부). 스냅샷 이후 옛 DB 에 들어온
쓰기 — 가입·비밀번호 변경·주문·결제·공유·권한 변경 — 는 옮겨지지 않으므로 순서를 지킨다.

1. 새 Supabase 프로젝트 → `DATABASE_URL=<새 DB> uv run alembic upgrade head`
2. `deploy/deploy.ps1` 로 `dragongemma-back` 첫 배포 (`.env` = 새 DB · 옛 백엔드와 같은
   `SAJU_ACCESS_TOKEN_SECRET`). 아직 아무도 이 서비스를 부르지 않는다.
3. **옛 서비스의 사주 결제를 닫는다** — `sajustock-back` 의 `TOSS_SECRET_KEY` 바인딩을 빼고
   재배포하면 `saju_payment_enabled` 가 거짓이 되어 주문 생성부터 막힌다. 결제창이 열린 채
   옛 백엔드에서 시작된 결제가 새 백엔드에서 승인되면 "주문 없음" 이 된다.
4. 이전 스크립트: 모의 실행 → `--execute`
5. 사주 프런트(Vercel `saju-stock`)의 **두 값을 한 배포에서 함께** 바꾼다:
   `SAJU_API_BASE_URL=<dragongemma-back URL>/api/v1`, `AUTH_DATABASE_URL=<새 DB>`.
   하나만 바꾸면 로그인(권한 판정)은 한 DB 를, 관리자 API 는 다른 DB 를 본다 — 회원 UUID 가
   같아 멀쩡해 보이지만 권한 변경·삭제가 엉뚱한 DB 에 들어간다.
6. 스모크: `/health` · 사주 차트 · 결제 설정 · 관리자 운영현황 · 이전한 리포트 링크 하나 열기
7. 옛 `sajustock-back` 의 `TOSS_SECRET_KEY` 는 주식에 필요 없으므로 되돌리지 않는다.

**실행 기록 (2026-12-14, 전환 완료)** — 위 순서와 다르게 한 점:

- **이전(4)을 배포(2)보다 먼저 했다.** 새 서비스는 min-instances 1 이라 뜨자마자 파기 배치가
  `batch_runs` 에 쓸 수 있고, 그러면 이전 스크립트가 "대상에 행이 있다" 며 거부한다.
- **3 을 건너뛰었다.** 옛 프런트·백엔드의 결제가 이미 막혀 있어서 `sajustock-back`(주식
  서비스)을 재배포할 이유가 없었다.
- 새 DB 는 **다른 앱(Prisma)과 같이 쓰는 기존 Supabase 프로젝트**다(사용자 결정). 테이블 이름은
  겹치지 않는다. 주소는 트랜잭션 풀러(6543) + `sslmode=require`.
- 프런트는 Vercel `saju-stock`(옛 저장소 sajuStock 연결)이 아니라 **새 프로젝트 `dragonjemma`**
  (이 저장소 `front/`)로 옮겼고, 도메인 `dragongemma.com`·`www.dragongemma.com` 도 그쪽으로
  옮겼다. `AUTH_URL`·`NEXT_PUBLIC_APP_ORIGIN` = `https://dragongemma.com`.
- 로컬 `back/.env` 의 옛 공유 DB 주소는 `OLD_DATABASE_URL` 로 남아 있다(앱은 읽지 않는다).

## 운영

```bash
docker compose up --build     # migrate → api(호스트 8001). DB 는 .env 의 Supabase
```

배포는 Cloud Run 서비스 `dragongemma-back` 이다 (주식 `sajustock-back` 과 같은 GCP 프로젝트).

- `deploy/deploy.ps1` — 로컬·수동. `.env` 의 비밀 값을 Secret Manager 로 올리고 배포한다.
  시크릿 이름에 **`DRAGONGEMMA_` 접두**가 붙는다 — 주식 백엔드의 `DATABASE_URL` 과 섞이지 않게.
- `.github/workflows/dragongemma-back-deploy.yml` — 검사 → 빌드 → 마이그레이션 → 배포 → 스모크.
  지금은 수동 실행만 켜 두었다(그 파일 머리말의 준비 순서).
