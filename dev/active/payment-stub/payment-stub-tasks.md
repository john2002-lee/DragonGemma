# payment-stub — tasks

- [x] Back tests (RED): confirm stub for saju + talisman, paywall flag
- [x] Back impl: services, schemas, repos, config, endpoints, delete integrations/payment
- [x] Back docs/env: .env.example, deploy/secret-keys.txt, README, api-spec
- [x] Back verify: pytest 255 pass (37 pre-existing DB errors), ruff check clean
- [x] Front: NoticeDialog (shared/ui)
- [x] Front: PayButton + PurchaseCard (saju)
- [x] Front: TalismanCheckout
- [x] Front: BFF confirm route comment
- [x] Front: delete pay pages/screens, parseConfirmParams, payment-mode toss items, SDK dep, env key, robots, legacy test, NoticePopup test notice
- [x] Front verify: test 362 pass, tsc, lint, build
- [x] E2E (Playwright, next start + uvicorn :8000): talisman order→stub→order page→download 200; saju teaser→dialog→stub→/saju/reports/{token} report 200; Esc closes w/o side effects
- [x] code-reviewer agent → fixes (dialog drag-out, backdrop focus loss fixed; re-verified in browser)
- [x] Report (incl. commit scoping vs user WIP)
