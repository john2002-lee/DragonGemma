# saju-db-split — tasks

- [x] 0. USER: new Supabase project (Tokyo), transaction pooler URL; back/.env DATABASE_URL→OLD_DATABASE_URL, new DATABASE_URL
- [x] 1. Verify .env shape (hidden); `alembic upgrade head` on new DB → 0001_baseline
- [x] 2. migrate_from_sajustock dry run → counts match; `--execute`
- [x] 3. deploy.ps1 → dragongemma-back (DRAGONGEMMA_* secrets)
- [x] 4. Smoke new service URL: health, payment config, openapi webhook, chart, admin, migrated token lookup, stub order
- [x] 5. USER: Vercel saju-stock env SAJU_API_BASE_URL + AUTH_DATABASE_URL together → Redeploy; local front/.env.local too
- [x] 6. Prod smoke www.dragongemma.com: confirm 200, report, download, login, admin; Cloud Run logs
- [x] 7. README 전환 순서 update; dev docs; commit docs
- [x] Follow-up: GH Actions on.push + setup-cicd.ps1 (PR #3)
- [x] Follow-up: Cloud Run right-size 1 vCPU/512Mi (PR #4)
- [ ] Watch OOM at 512Mi; optional cleanup of old data/projects (ask first)
