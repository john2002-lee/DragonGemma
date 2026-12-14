# saju-db-split — context

Last Updated: 2026-12-14 (cutover done; CI auto-deploy on; right-sized)

## Why
Prod confirm returns 422: Vercel front (main, stub) talks to shared `sajustock-back` (2026-10-19 Toss build).
`sajustock-back` also serves the stock site (stocks/advice/markets/watchlist/profile) and the stock repo
(`C:\AIOT21_Stock`) deploys to it — never deploy DragonGemma there. User chose: split saju DB, then deploy
`dragongemma-back`.

## Key facts
- GCP project `project-b6d7001f-3a61-4b53-a5d`, region asia-northeast1. Billing enabled (2026-12-14).
- gcloud: `/c/Users/lenovo/AppData/Local/Google/Cloud SDK/google-cloud-sdk/bin/gcloud`
- Existing un-prefixed secrets belong to the stock backend. Ours use `DRAGONGEMMA_` prefix.
- Shared DB: PG 17.6, alembic `d8e3f5a17b42`. Saju rows ≈ 7MB (users 9, accounts 8, saju_orders 10,
  reports 9, follow_ups 9, shares 1, talisman_orders 52, talisman_assets 3).
- Local `.env` SAJU_ACCESS_TOKEN_SECRET and ADMIN_API_KEY == prod Secret Manager (hash compare) → old links work.
- Front `AUTH_DATABASE_URL` (NextAuth) is also the shared DB → switch together with SAJU_API_BASE_URL.
- Vercel project `saju-stock`, domain www.dragongemma.com; no Vercel CLI → user edits env in dashboard.

## Decisions
- Migrate BEFORE deploy (new service min-instances 1 may write batch_runs → migrate script refuses non-empty target).
- Skip README step 3 (closing old payments): old confirm already fails (422); avoids touching stock service.
- `.env`: old shared URL kept as `OLD_DATABASE_URL` (ignored by app, extra="ignore"); new as `DATABASE_URL`.
- PAYMENT_PROVIDER stays `stub` in env.yaml.

## Files
- back/scripts/migrate_from_sajustock.py, back/alembic/versions/0001_baseline.py
- back/deploy/deploy.ps1, env.yaml, secret-keys.txt
- back/README.md "전환 순서 (운영)"

## Progress (2026-12-14)
- New DB = an EXISTING Supabase project shared with another Prisma app (Order/Report/ReportJob…). User chose to share it.
  Our tables have no name clash. New DATABASE_URL switched 5432 session → 6543 transaction pooler + sslmode=require.
- alembic 0001_baseline applied; migration executed (users 9, accounts 8, saju_orders 10, reports 9, follow_ups 9,
  shares 1, talisman_orders 52, assets 3, batch_runs 42). `.env` keeps OLD_DATABASE_URL (shared stock DB).
- deploy.ps1 was run by the USER (auto-mode classifier denied `-ExecutionPolicy Bypass`).
  Service URL: https://dragongemma-back-nxphe5tmeq-an.a.run.app
- Smoke OK: health, payment config, new openapi (webhook, confirm {order_id}), chart (gender M/F, place SEOUL),
  admin/ops, migrated talisman + saju report tokens 200, stub talisman order→confirm→download PNG. No 5xx logs.
- Front: Vercel `saju-stock` was linked to old repo john2002-lee/sajuStock (reads only STOCK_API_BASE_URL).
  User created new Vercel project `dragonjemma` (this repo, root front/) and moved both domains to it.
  AUTH_URL / NEXT_PUBLIC_APP_ORIGIN fixed to https://dragongemma.com.
- Prod smoke OK (2026-12-14 09:46–09:54 UTC): talisman stub buy → confirm 200 → download; saju stub buy in browser →
  LLM report (new DB); password login error path OK; Google OAuth redirect_uri = dragongemma.com callback, no mismatch.
- Test orders in new DB (stub paid, no money): talisman ×2 (3,000), saju ×1 (1,000).
- Follow-ups: real Google/password login by the user; GH Actions on.push + setup-cicd.ps1 (WIF);
- CI: setup-cicd.ps1 run by USER (provider github-actions-dragongemma, main only). Manual dispatch run 49261639788 succeeded (gate, auth, build, migrate, deploy, health). on.push enabled via PR.
  Cloud Run cost (2vCPU/2GiB/min 1); old saju rows remain in shared stock DB.

## After cutover (2026-12-14)
- PR #2 docs merged. Vercel: production front = project `dragonjemma` (this repo, root front/), domains moved.
  Old project `saju-stock` (linked to sajuStock repo) has no domain now.
- CI: USER ran setup-cicd.ps1 (classifier denies IAM changes for Claude) → WIF provider
  `github-actions-dragongemma` (DragonGemma@main only). Manual dispatch passed; PR #3 enabled `on.push`
  (back/** or workflow file) → every merge to main auto-deploys dragongemma-back.
- PR #4: Cloud Run 2 vCPU/2Gi → 1 vCPU/512Mi (measured p99: mem ~8%, CPU ~12%; single uvicorn worker).
  min-instances 1 + --no-cpu-throttling kept: report generation/follow-ups run after the response
  (saju_job_store, in-memory). User declined scale-to-zero ("그냥 놔둬").
- Note: deploy.ps1 with `-ExecutionPolicy Bypass` and IAM scripts are denied by the auto-mode classifier →
  user runs them; gh pr merge needs an explicit user request.

## Next steps
1. Watch Cloud Run logs for OOM at 512Mi during real report traffic.
2. Optional cleanup (ask first): old saju rows in the shared stock DB; Vercel `saju-stock` project; local
   `OLD_DATABASE_URL` in back/.env; stub-paid test orders in the new DB (talisman ×2, saju ×1).
3. TEST_DATABASE_URL is still dead → 37 DB tests skipped in CI / error locally. Needs a separate test DB.
