# transaction-records tasks

- [x] DB tests written (RED by ImportError): paid_at, archive, no-report, needs_attention, pending archived too (after review), unexpired kept, no-duplicate, record expiry — tests/test_saju_order_records.py
- [x] non-DB tests: model column allowlist + no FK (test_saju_order_record_model.py), record_expiry_cutoff (leap day), purge two-phase + batch detail
- [x] model (SajuOrderRow.paid_at, SajuOrderRecordRow) + migration 0002 (+ alembic/env.py import)
- [x] repository: mark_paid paid_at, delete_expired archive+delete one commit (PurgeResult), delete_expired_records
- [x] config transaction_record_retention_years=5 (ge=5) + purge service PurgeOutcome + detail
- [x] privacy policy wording (5 years) — rendered locally
- [x] verify CI mode: 324 passed / 45 skipped (8 new DB tests skipped), ruff check; front tsc/eslint/377 tests
- [x] code-reviewer → fixes (applied #1 EXISTS guard, #2 archive pending too, #3 talisman wording, #4 full item list, #5 refund note, #6 server_default, #8 records expiry first; skipped #7 backfill, #9 hardcoded 5, #10 wording, #11 result types)
- [x] verify with TEST_DATABASE_URL — local Postgres 17 `dragongemma_test`: 370 passed; alembic up/down/up + `alembic check` clean (scratch DB `dragongemma_migrate_check`, left empty)
- [x] commit 9e3a810 / PR #12 / merged e0d48ff (2026-12-23) → CI run 51348448258
- [x] CI alembic job + deploy succeed (run 51348448258, revision dragongemma-back-00011-tdg 100%)
- [x] prod DB (Supabase 사주 `tgfzcjyvbvpapihaghxt`): `saju_order_records` exists, `saju_orders.paid_at` exists, alembic at `0002_saju_order_records`
- [x] next purge run (2026-12-23 13:59 UTC): "보관 7일 · 장부 이관 5건 · 장부 만료 0건" — verified against prod
