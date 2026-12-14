# 사주 DB 분리 → `dragongemma-back` 첫 배포 → 프론트 전환

## Context
운영 결제가 깨져 있다. 사이트는 www.dragongemma.com(Vercel 프로젝트 `saju-stock`)이다.
- **어긋난 버전:** 프론트는 main(stub 결제)인데, 백엔드는 주식과 같이 쓰는 `sajustock-back`이고 2026-10-19 토스 버전이다.
- **증상:** 결제 확인이 422로 실패한다.
- **이미 확정된 것:** 사주 백엔드를 그 서비스에 덮어쓰면 주식 API가 사라진다.
  - 사주 백엔드는 처음부터 별도 서비스 `dragongemma-back` + 사주 전용 DB로 가도록 설계돼 있다(2026-11-16 분리 작업).
  - 그런데 **DB 분리와 첫 배포가 끝나지 않았다.** `back/.env`의 `DATABASE_URL` = 주식 DB(공유)이고, `DRAGONGEMMA_*` 시크릿과 서비스가 없다.
- 사용자가 **B 방식(전용 DB 분리 후 배포)** 을 골랐다.

필요한 도구와 절차는 이미 저장소에 있다. 이번 작업은 그 절차를 실행하는 것이다.
- `back/scripts/migrate_from_sajustock.py`: 모의 실행이 기본이고, 원본은 읽기 전용으로 연다. 대상이 비어 있지 않으면 거부하고, 대상 쪽은 한 트랜잭션으로 쓰며, 옮긴 뒤 건수를 대조한다.
- `back/alembic/versions/0001_baseline.py`: 사주 전용 스키마. NextAuth 테이블도 포함한다.
- `back/deploy/deploy.ps1`: `DRAGONGEMMA_` 시크릿을 올리고, 빌드 → `dragongemma-back` 배포까지 한다. 주식 DB 주소면 거부한다.
- `back/README.md`의 "전환 순서 (운영)".

## 조사로 확인한 사실
- **옮길 데이터(공유 DB):**
  - users 9, accounts 8, saju_orders 10, saju_reports 9, follow_ups 9, shares 1
  - talisman_orders 52, talisman_assets 3(5MB 이미지), batch_runs(saju_purge만)
  - 합계 약 7MB. 공유 DB는 PG 17.6, alembic `d8e3f5a17b42`(스크립트가 기대하는 원본 리비전)이다.
- **링크·키 호환:** 로컬 `.env`의 `SAJU_ACCESS_TOKEN_SECRET`·`ADMIN_API_KEY`가 운영 Secret Manager 값과 **같다**(해시 비교).
  - 접근 토큰은 `derive_access_token(order_id, secret)`이라 비밀이 같아야 기존 리포트·부적 링크가 그대로 열린다.
- **프론트 DB 주소:** 프론트 로그인 DB(`AUTH_DATABASE_URL`)도 공유 DB다. 백엔드 주소와 **같은 배포에서 함께** 바꿔야 한다(README 5단계).
- **옛 서비스 결제는 이미 닫혀 있다.** 지금 422라 결제가 끝나지 않으므로, README 3단계(옛 서비스 결제 닫기 = `sajustock-back` 재배포)는 **건너뛴다** → 주식 서비스는 건드리지 않는다.
- **순서 변경 — 이전을 배포보다 먼저 한다.** README는 배포 → 이전 순서지만 반대로 한다.
  - 새 서비스는 min-instances 1이라 뜨자마자 파기 배치가 `batch_runs`에 쓸 수 있다.
  - 그러면 대상이 비어 있지 않아서 이전 스크립트가 거부한다.

## 단계

### 0. 사용자 작업 (내가 대신할 수 없음)
1. Supabase에서 **새 프로젝트**를 만든다. 리전은 **Northeast Asia (Tokyo) ap-northeast-1**이다(Cloud Run과 같은 리전).
2. Connect → **Transaction pooler**(포트 6543) 연결 문자열에 DB 비밀번호를 넣는다.
3. `back/.env`를 고친다.
   - 기존 `DATABASE_URL=` 줄 → 이름만 `OLD_DATABASE_URL=`로 바꾼다(값 유지).
   - 새 줄 `DATABASE_URL=<새 DB 주소>`를 추가한다.
   - 설정은 `extra="ignore"`라 앱은 `OLD_DATABASE_URL`을 무시한다.

### 1. 새 DB 스키마 (back/)
- `.env` 형식을 출력 없이 확인한다: 두 주소 모두 Postgres이고, 서로 다른 프로젝트(`postgres.<ref>` 사용자명이 다름)인지.
- `uv run alembic upgrade head`를 돌린다(`.env`의 새 `DATABASE_URL` 사용). 결과 `alembic_version = 0001_baseline`을 확인한다.

### 2. 데이터 이전
- 모의 실행: `uv run python -m scripts.migrate_from_sajustock --source-url "$OLD" --target-url "$NEW"`
  - 주소는 `.env`에서 셸 변수로 읽어 넘기고 화면에 찍지 않는다.
  - 예상 건수가 위 표와 맞는지 확인한다.
- 실행: 같은 명령에 `--execute`를 붙인다. 스크립트가 건수를 대조하고 커밋한다.

### 3. `dragongemma-back` 첫 배포
- `back/deploy/deploy.ps1`을 기본 인자로 실행한다(서비스 `dragongemma-back`, 접두 `DRAGONGEMMA_`). 하는 일:
  1. `.env` 비밀(DATABASE_URL=새 DB, GEMINI_API_KEY, ADMIN_API_KEY, SAJU_ACCESS_TOKEN_SECRET, AMPLITUDE_AI_API_KEY, PORTONE_API_SECRET)을 `DRAGONGEMMA_*`로 새로 등록한다.
  2. Cloud Build로 이미지를 빌드하고 Cloud Run에 배포한다.
- `deploy/env.yaml`은 `PAYMENT_PROVIDER: "stub"` 그대로 둔다. 지금 프론트와 같은 확인 팝업 방식이다.
- 비용 고지: 스크립트 설정은 2 vCPU · 2GiB · min-instances 1 · CPU 상시 할당이다. 상시 1대가 `sajustock-back`과 별도로 과금된다. 설정값은 바꾸지 않고 보고만 한다.

### 4. 새 서비스 스모크 (프론트 전환 전, 직접 URL로)
- `/health` 200.
- `/api/v1/saju/payment/config` → enabled true.
- `/openapi.json`에 `/payments/portone/webhook`이 있는지(새 코드인지).
- 사주 차트 POST 200.
- 관리자 운영현황을 `ADMIN_API_KEY`로 조회한다.
- **이전한 부적 주문 하나를 토큰으로 조회한다:** 토큰은 `derive_access_token(order_id, secret)`로 로컬에서 계산하고 화면에 찍지 않는다. 기존 링크가 새 DB에서 열리는지 확인하는 단계다.
- 주문 생성 → stub 확인 → paid가 되는지: 새 DB에 테스트 주문이 1건 생긴다(사전 고지).

### 5. 프론트 전환 (사용자 작업 — Vercel CLI 없음)
- Vercel `saju-stock` → Settings → Environment Variables(Production)에서 **두 값을 함께** 바꾼다.
  - `SAJU_API_BASE_URL=<dragongemma-back URL>/api/v1`: 지금은 옛 이름 `STOCK_API_BASE_URL`을 쓰고 있다. 새 이름이 우선이라 추가만 하면 된다.
  - `AUTH_DATABASE_URL=<새 DB 주소>`
- 그다음 Redeploy한다.
- 로컬 `front/.env.local`도 같은 두 값으로 맞춘다(로컬 개발이 주식 DB에 쓰지 않게).

### 6. 운영 스모크 (www.dragongemma.com)
- 홈 200 → 부적 결제(stub) → 다운로드 / 사주 결제(stub) → 리포트 생성.
- 결제 확인이 422가 아니라 200인지 확인한다.
- 로그인(기존 계정)과 관리자 페이지를 확인한다.
- Cloud Run 로그에 오류가 없는지 본다.

### 7. 정리
- dev docs `dev/active/saju-db-split/` 3종을 만든다(시작 시)·갱신한다(종료 시).
- README "전환 순서"를 갱신한다: 실제로 한 순서(이전 → 배포, 3단계 생략 사유)와 완료 날짜.
- 이 변경은 커밋한다(문서만). 푸시는 요청 시에만 한다.
- **하지 않는 것:**
  - `sajustock-back`·주식 시크릿·옛 DB 데이터 변경 — 옛 DB의 사주 행은 그대로 남는다.
  - GitHub Actions `on.push` 켜기·`setup-cicd.ps1`(WIF) — 다음 작업으로 보고만 한다.

## 위험과 대응
- **전환 사이에 옛 DB에 들어온 쓰기는 옮겨지지 않는다.** 대상은 이전 스냅샷부터 Vercel 전환까지의 가입·주문이다.
  - 결제는 422로 막혀 있어 유료 데이터 손실은 없다.
  - 그 사이 가입자는 다시 가입해야 할 수 있다. 이 창을 짧게 유지한다(2 → 5단계 연속 진행).
- **이전 실패:** 대상은 한 트랜잭션이라 남는 게 없다. 원인을 고친 뒤 재실행한다.
- **배포 실패:** 아직 아무도 새 서비스를 부르지 않으므로 운영 영향은 없다.
- **롤백:** Vercel 환경변수를 원래 값으로 돌리고 Redeploy하면 즉시 이전 상태로 돌아간다. 옛 DB와 서비스는 그대로다.

## 검증 요약
- 이전: 스크립트의 건수 대조 통과(원본 = 대상).
- 배포: 4단계 스모크 전부 통과, 특히 이전된 주문 토큰 조회 200.
- 운영: 6단계에서 결제 확인 200, 리포트 생성, 다운로드, 로그인 확인.
