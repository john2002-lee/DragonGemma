# 사주 주문 거래 기록 5년 보관

## Context
KICC 이지페이 계약 제4조 ②는 거래 증빙자료(상품제공내역 등)를 **5년 보관**하라고 요구한다. 제4조 ③은 요청을 받으면 3영업일 안에 제출하라고 한다. 전자상거래법 시행령 제6조도 결제·공급 기록을 5년 보관하라고 요구한다.

지금 사주 주문은 7일 뒤 `saju_orders` 행이 **통째로 삭제**된다(`SajuOrderRepository.delete_expired`, `saju_purge_service`). 리포트와 추가 질문은 CASCADE로 함께 지워진다.
- 그래서 금액, 결제 id, 결제 시각, 리포트를 제공한 사실이 모두 사라진다.
- 차지백이나 "본인 미사용" 분쟁(제9조)이 나도 낼 증빙이 없다.
- 개인정보처리방침의 "법령상 거래 기록은 보존할 수 있다"는 말과도 어긋난다.

부적 주문(`talisman_orders`)은 개인정보가 없고 파기 대상도 아니라 **이미 남아 있다.** 이번 범위에서 뺀다.

목표:
- 생년월일시·리포트 본문·추가 질문은 지금처럼 7일 뒤 지운다.
- 개인정보가 없는 거래 장부만 5년 남긴다.

## 접근 — 파기 직전에 같은 트랜잭션에서 장부로 옮긴다
파기 배치가 만료된 주문을 지우기 직전에, **같은 트랜잭션에서** 거래 기록을 새 테이블 `saju_order_records`로 복사한다(INSERT … SELECT).
- 복사가 실패하면 삭제도 되돌아간다. 기록 없이 지워지는 일이 없다.
- 결제 확인이나 리포트 생성 같은 hot path는 건드리지 않는다.
- 아직 7일이 안 된 주문은 원래 행에 정보가 그대로 있다. 분쟁 증빙은 "`saju_orders` 아니면 `saju_order_records`" 둘 중 한 곳에 항상 있다.
- **복사 대상:** `paid`·`needs_attention` 주문만. 결제가 없었던 `pending` 주문은 거래가 아니고 생년월일만 담고 있으니 지금처럼 그냥 지운다.

### `saju_order_records` (개인정보 없음)
| 컬럼 | 출처 |
|---|---|
| `order_id` PK (= 포트원 결제 id) | `saju_orders.id` |
| `amount`, `currency`, `status`, `attention_reason` | `saju_orders` |
| `payment_key` | `saju_orders.payment_key` |
| `ordered_at` | `saju_orders.created_at` |
| `paid_at` (nullable) | `saju_orders.paid_at` — **새 컬럼**, 아래 참고 |
| `report_delivered_at` (nullable), `report_source` | `saju_reports.created_at`, `.source` |
| `follow_ups_answered` | `saju_follow_ups` 중 `answered` 수 |
| `created_at`(=보관 시작), `updated_at` | `TimestampMixin` |

생년월일·티저·리포트 본문·질문 내용·접근 토큰 해시는 **넣지 않는다.**

### `saju_orders.paid_at` 추가
사주 주문에는 결제 시각이 없다. `updated_at`은 공유 링크를 만들 때도 움직여서 결제 시각으로 쓸 수 없다. 부적의 `TalismanOrderRow.paid_at`과 같은 규칙으로 `mark_paid`에서 채운다. 기존 행은 null로 둔다(정확한 시각은 포트원에 있다).

### 장부 자체의 파기
같은 배치에서 `ordered_at`이 5년 지난 장부를 지운다. 설정값 `transaction_record_retention_years: int = 5`.

## 바꿀 파일
- **`back/app/models/saju_order.py`**
  - `SajuOrderRow.paid_at` 추가
  - 새 모델 `SajuOrderRecordRow` (같은 파일 또는 `models/saju_order_record.py`, 모델 등록부 확인)
- **`back/alembic/versions/0002_saju_order_records.py`**
  - `saju_orders.paid_at` 컬럼 추가, `saju_order_records` 테이블 생성, `ordered_at` 인덱스
  - 공유 DB(다른 Prisma 앱)와 테이블 이름이 겹치지 않는지 확인
  - CI가 배포 전에 alembic job으로 자동 적용한다
- **`back/app/repositories/saju_order.py`**
  - `mark_paid`가 `paid_at`을 채운다
  - `delete_expired` → 만료 주문 중 paid·needs_attention을 장부로 INSERT … SELECT(리포트 LEFT JOIN, 추가 질문 수는 서브쿼리)한 뒤 DELETE. 한 번만 commit한다.
  - 반환값: (보관 수, 삭제 수)
  - 이미 장부에 있는 id는 `ON CONFLICT DO NOTHING`으로 건너뛴다(재시도 안전)
  - 새 메서드 `delete_expired_records(cutoff)`
- **`back/app/services/saju_purge_service.py`**
  - `purge_expired`가 두 단계를 부른다
  - 로그와 `batch_runs` detail에 "보관 N건 · 파기 M건 · 장부 만료 K건"을 남긴다
- **`back/app/core/config.py`**: `transaction_record_retention_years`
- **`front/src/app/(legal)/privacy/page.tsx`** 제1조·제3조
  - 사주 주문의 거래 기록(주문 번호, 금액, 결제 상태·식별자, 결제·제공 시각)은 전자상거래법에 따라 **5년** 보관 후 파기한다고 명시
  - 생년월일시·리포트 본문·추가 질문은 7일 그대로
- 주석: 모델과 파기 서비스 docstring에 "왜 장부가 따로 있나"(계약 제4조, 전자상거래법)를 적는다

**하지 않는 것:** 부적 주문 변경, 관리자 화면 장부 조회 UI(필요하면 SQL로 조회), 열람 로그 추가.

## TDD 순서
1. `paid_at`: `mark_paid` 후 값이 채워지는지 (DB 테스트)
2. 장부 보관:
   - 만료된 paid 주문 → 장부에 1행, 원래 주문·리포트·추가 질문은 삭제
   - 장부에 생년월일·본문이 없음
   - `report_delivered_at`·`follow_ups_answered` 값이 맞음
3. `pending` 만료 주문은 장부에 남지 않고 삭제만 됨
4. 아직 만료되지 않은 주문은 그대로 있음
5. 같은 배치를 두 번 돌려도 장부가 중복되지 않음
6. 장부 5년 만료 삭제
7. 서비스 단위 테스트(가짜 세션): 기록 detail 문구, 실패 시 롤백·재시도 동작 유지

## 전제 — 테스트 DB
2~6번은 실제 Postgres가 필요하다(`db_session` 픽스처, `tests/conftest.py`).
- `back/.env`의 `TEST_DATABASE_URL`(Supabase `yagqtcbxrjxyymlbotav`, ap-south-1)은 2026-12-23 접속 결과 `tenant/user not found`다. 프로젝트가 일시정지됐거나 삭제된 상태다.
- **사용자 작업:**
  - 일시정지라면 Supabase 대시보드에서 Restore한다.
  - 삭제됐다면 새 무료 프로젝트를 만들어 Session pooler(5432) 주소를 `TEST_DATABASE_URL`에 넣는다.
  - conftest는 운영 DB와 같은 주소면 거부한다.
- 살아나면 기존 DB 테스트 37개도 다시 돈다.

## 검증
- `uv run pytest -q`(TEST_DATABASE_URL 사용): 새 테스트 + 기존 DB 테스트 37개 포함 전부 통과. 앞서 실패하던 DB 테스트가 있으면 그대로 보고한다.
- `SKIP_DB_TESTS=1 TEST_DATABASE_URL= uv run pytest -q`: CI와 같은 조건, ruff
- 테스트 DB에 `alembic upgrade head` → `downgrade -1` → `upgrade head`로 왕복 확인
- 프론트: tsc, eslint, `npm test`, 로컬에서 `/privacy` 문구 확인
- code-reviewer 에이전트 리뷰 → 반영
- 배포 후(사용자 요청 시 머지): CI alembic job 성공, 운영 DB에 테이블 생성 확인, 다음 파기 배치의 `batch_runs` detail 확인
- dev docs: `dev/active/transaction-records/` 3종
