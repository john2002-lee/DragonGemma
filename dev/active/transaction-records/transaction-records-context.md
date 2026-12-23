# transaction-records context

Last Updated: 2026-12-23 (DONE — first purge on new code verified in production)

## Why
KICC 이지페이 계약(2026-12-23) 제4조 ②: 거래 증빙 5년 보관, ③: 요청 시 3영업일 내 제출.
전자상거래법 시행령 제6조: 결제·공급 기록 5년. 사주 주문은 7일 뒤 행 전체가 지워져(CASCADE)
증빙이 남지 않았다. 부적 주문은 개인정보가 없고 파기 대상이 아니라 범위 밖.

## Key files
- back/app/models/saju_order.py — SajuOrderRow(+paid_at), new SajuOrderRecordRow
- back/alembic/versions/0002_saju_order_records.py — new
- back/app/repositories/saju_order.py — mark_paid(paid_at), delete_expired(archive+delete), delete_expired_records
- back/app/services/saju_purge_service.py — two-phase purge, batch_runs detail
- back/app/core/config.py — transaction_record_retention_years=5
- back/alembic/env.py — import new model
- front/src/app/(legal)/privacy/page.tsx — 5-year wording
- tests: back/tests/test_saju_order_records.py (DB), test_saju_purge_service.py (fakes)

## Decisions
- Archive at purge time, same transaction (INSERT…SELECT then DELETE). Hot path untouched.
- Only paid / needs_attention are archived; pending is deleted as before.
- Record has no PII (no birth/teaser/report/questions/token hash).
- Record expiry keyed on ordered_at, 5 years.

## Blockers
- TEST_DATABASE_URL (Supabase yagqtcbxrjxyymlbotav, ap-south-1) → "tenant/user not found".
  User must restore or create a test project. DB tests written but not run until then.

## Progress notes (2026-12-23)
- Column renamed vs plan: follow_ups_answered → follow_ups_spent (answered + refused, same as slot spending rule).
- Prod DB read-only check: no *record* tables, alembic at 0001_baseline, saju_orders.paid_at absent.
- CI runs only `ruff check` (no format check); formatted only files that were clean before + new files.
- Compiled SQL checked: INSERT…SELECT…ON CONFLICT (order_id) DO NOTHING → DELETE → single COMMIT.
- Same branch also carries the KICC wording in terms/privacy (from the contract review).

## Review decisions (2026-12-23)
- Archive ALL expired orders (pending too), not only paid/needs_attention — status-flip race safety; privacy text says unpaid orders are kept too.
- DELETE guarded by `EXISTS(record)` so an order is never deleted without its record.
- Records expiry runs before archiving in `purge_expired`.
- Column is `follow_ups_spent` (answered + refused), not `follow_ups_answered`.
- Privacy: `TRANSACTION_RECORD_ITEMS` constant mirrors `SajuOrderRecordRow` columns; talisman orders stated as kept with no deletion deadline.
- Test DB moved to local Postgres 17 (Supabase test project gone). Fixed env-dependent `test_admin_is_closed_when_the_key_is_missing` (monkeypatch admin_api_key=None).

## Test DB (2026-12-23)
- Supabase test project `yagqtcbxrjxyymlbotav` is gone ("tenant/user not found"); user could not create a new one (free plan already has 2 projects: aiot21, 사주).
- `back/.env` TEST_DATABASE_URL now → local Postgres 17 service `postgresql-x64-17`, `localhost:5432/dragongemma_test` (password set by user, not in chat).
- Scratch DB `dragongemma_migrate_check` (same server) used for alembic round-trip; left at base (empty). User may drop it in pgAdmin.

## Shipped
- Commit 9e3a810, PR #12 (https://github.com/john2002-lee/DragonGemma/pull/12), merge e0d48ff → CI run 51348448258.
- Production DB = Supabase project **사주** `tgfzcjyvbvpapihaghxt` (ap-northeast-1), confirmed by user screenshot. Free plan: no backups.
- Migration is additive only (new table + nullable column).

## Production verification (2026-12-23, read-only)
- User test order `0d027763`: paid, `paid_at` stamped 14:01:31 UTC, report `llm`, 3 follow-ups.
- First purge on new code (13:59:03 UTC): archived 5 orders (all ordered 12-14..12-15, before the 12-16 13:59 cutoff); 12-18+ orders untouched.
- Records match source (amount, currency, status, times, report_source llm/fallback, follow_ups_spent 0/3/0/0/1); 0 records still in saju_orders; 0 orphan reports/follow-ups.
- Revision 00011 logs: no ERROR; only 409 `saju_report_generating` while the report was being generated (normal polling).
- Known, accepted: pre-deploy orders have `paid_at` null in records (no backfill; PortOne has the time); two 12-14 records have no payment_key (source rows had none); all records so far are KICC test payments — decide on cleanup when switching to the live channel (otherwise auto-expire after 5 years).
- 12-21 live-test pending order `0bde14f8` will be archived as `pending` around 12-28.

## Status
Complete. No open tasks.
