# transaction-records tasks

- [x] DB tests written (RED by ImportError): paid_at, archive, no-report, needs_attention, pending not archived, unexpired kept, no-duplicate, record expiry — tests/test_saju_order_records.py
- [x] non-DB tests: model column allowlist + no FK (test_saju_order_record_model.py), record_expiry_cutoff (leap day), purge two-phase + batch detail
- [x] model (SajuOrderRow.paid_at, SajuOrderRecordRow) + migration 0002 (+ alembic/env.py import)
- [x] repository: mark_paid paid_at, delete_expired archive+delete one commit (PurgeResult), delete_expired_records
- [x] config transaction_record_retention_years=5 (ge=5) + purge service PurgeOutcome + detail
- [x] privacy policy wording (5 years) — rendered locally
- [x] verify CI mode: 324 passed / 45 skipped (8 new DB tests skipped), ruff check; front tsc/eslint/377 tests
- [x] code-reviewer → fixes (applied #1 EXISTS guard, #2 archive pending too, #3 talisman wording, #4 full item list, #5 refund note, #6 server_default, #8 records expiry first; skipped #7 backfill, #9 hardcoded 5, #10 wording, #11 result types)
- [x] verify with TEST_DATABASE_URL — local Postgres 17 `dragongemma_test`: 370 passed; alembic up/down/up + `alembic check` clean (scratch DB `dragongemma_migrate_check`, left empty)
- [ ] commit / PR / merge (on request) → CI alembic job + prod table + batch detail
