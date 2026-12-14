# saju-db-split — context

Last Updated: 2026-12-14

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
