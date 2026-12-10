# payment-stub — context

Last Updated: 2026-12-10

## Goal
Remove Toss Payments. Pay button → dialog "결제 기능은 아직 미구현 중입니다." → [확인] → treat as paid, continue flow.

## Branch
`feat/payment-stub` (from main). Working tree also carries the user's uncommitted WIP (32 files) — commit only this task's hunks.

## Key facts (from flow mapping)
- Post-payment needs only: order row `status="paid"` (+ `paid_at` for talisman) and access token (hash written at create_order).
- `payment_key` nullable UNIQUE → set None.
- Flag `settings.saju_payment_enabled` gates orders + `_deny_unpaid_full_reading` (402) → redefine as `bool(saju_access_token_secret)`.
- Saju: create_order (saju_order_service.py) → confirm_payment → `_start_delivery` spawns report job → front `/saju/reports/{token}` polls.
- Talisman: create_order → confirm_payment → mark_paid(order, key, paid_at) → front `/talisman/orders/{token}` → download.
- Front: PayButton.tsx / PurchaseCard.tsx (saju), TalismanCheckout.tsx; BFF confirm routes `app/api/{saju,talismans}/payments/confirm/route.ts`.
- No modal in shared/ui → new `NoticeDialog`.

## Decisions
- Keep endpoint paths; confirm body = `{order_id}`.
- Removed Toss code is NOT kept as commented-out code; TODO(payment) comments point to the git history.
- Analytics: keep purchase_clicked; do not fire checkout_opened / payment_confirmed / trackRevenue.
- Legal copy untouched.

## Caveat
Local back uses the same Supabase DB as front auth (likely prod) → manual E2E creates real rows.
