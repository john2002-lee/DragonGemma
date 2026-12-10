# split-audit — Plan

Goal (user, 2026-12-02): audit the saju split (SajuStock monorepo -> A_DragonGemma) for mistakes,
fix what is wrong, verify everything runs, report.

Sources
- Original monorepo: C:\AIOT21\SajuStock (working tree incl. uncommitted changes; dev/active/dragongemma-back-split)
- Stock split: C:\AIOT21_Stock (user says: take missing pieces from here)
- Saju split: C:\A_DragonGemma (this repo)

Steps
1. Baseline: back pytest (no-DB mode) + ruff, front test + tsc + eslint
2. File-level diff of S vs D (back, front, root, .github)
3. Parallel review: backend split correctness / frontend + repo-level (CI, gitignore, docs)
4. Fix confirmed issues (minimal, root-cause)
5. Runtime: back/.env, DB-backed tests, alembic on scratch DB, E2E via browser
6. Report
