# split-audit — Context
Last Updated: 2026-12-02 (done; uncommitted, awaiting user)

## Facts
- Baseline green: back 240 passed / 37 skipped (SKIP_DB_TESTS), ruff clean; front 381 tests, tsc, eslint clean
- D/front == S/front working tree (only next-env.d.ts differs)
- D/back came from S/A_DragonGemma/back; README, deploy.ps1, setup-cicd.ps1, scripts/repo_paths.py adjusted after
- Saju still uses the SHARED SajuStock DB (back DATABASE_URL == front AUTH_DATABASE_URL == stock DB). Separate saju DB cutover not done
- front/.env.local uses legacy STOCK_API_BASE_URL=http://localhost:8000/api/v1 (README/back default 8001)
- back/.env missing; creating it by copying from SajuStock/back/.env was denied by permission classifier -> ask user
- Shell has GEMINI_API_KEY empty + GEMINI_MODEL=gemini-3-pro-image-preview -> must `env -u` when launching

## Decisions
- Never run alembic upgrade against the shared DB (its alembic_version is the stock chain head)

## Findings & fixes (2026-12-02)
- FIXED: split re-lock bumped every dep (google-genai 2.19->3.3 major, sqlalchemy 2.1, fastapi 0.163, ...).
  genai 3.x defaults to API v1 -> system_instruction 400 -> every LLM call failed, reports fell back.
  Fix: uv.lock rebuilt from SajuStock/back/uv.lock (0 version changes, stock deps removed) + pyproject `google-genai<3`.
  Verified: scripts.verify_llm all PASS (source=llm); pytest 240/37skip; ruff clean.
- back/.env created (user approved) from SajuStock/back/.env, saju keys only.
- TEST_DATABASE_URL (ap-south-1 Supabase) is gone: "tenant/user not found" -> 37 DB tests cannot run. Ask user.
- Shared DB: visit_days and saju_purge batch stop after 2026-11-25 -> prod saju may write elsewhere / be down. Report to user.
- Stale port-8000 process (TaskStop does not kill uvicorn children on Windows) -> kill by PID.
