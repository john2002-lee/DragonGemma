# portone-kpn context

Last Updated: 2026-12-24 (KICC LIVE in production; talisman refund blocked by KICC C043)

## Key files
- back/app/core/config.py — payment_provider, portone_* settings, saju_payment_enabled
- back/app/integrations/payment/portone.py — SDK wrapper → PaymentLookup (new)
- back/app/services/payment_verification.py — PAID/금액/통화/채널 판정 (new)
- back/app/services/saju_order_service.py / talisman_order_service.py — confirm_payment TODO(payment) 자리
- back/app/api/v1/endpoints/payments.py — webhook (new)
- back/app/schemas/saju.py, talisman.py — checkout 필드
- front/src/features/saju/components/PayButton.tsx, talisman/components/TalismanCheckout.tsx
- front/src/lib/payment/portone.ts — requestPayment 래퍼 + parsePaymentRedirect (new)
- front/src/app/(saju)/saju/pay/complete, talisman/pay/complete (new)
- Old Toss implementation for reference: `git show c860fcf^:<path>` (PaySuccessScreen 등)

## Decisions
- paymentId = order id (uuid hex). payment_key stored = order id.
- PAYMENT_PROVIDER default portone (fail closed); stub explicit.
- forceRedirect:true → one completion path for PC and mobile.
- Lookup failure → 503 retryable, not needs_attention (GET is read-only; state unchanged).
- Mismatch (amount/currency/channel) → needs_attention.
- Webhook via official SDK verify; responds 503 on lookup failure so PortOne retries.

## Facts verified (2026-12-14)
- KPN: paymentId alnum only; test MID merchantest6 (결제창 일반, 과세); live MID + Secret(Passkey) after contract.
- Browser SDK 0.2.2: Currency accepts "KRW"; requestPayment → PaymentResponse|undefined; code present = failure.
- Server SDK portone-server-sdk 0.21.2: PaymentClient(secret).get_payment_async(payment_id=) ; errors PaymentNotFoundError etc.
  PaidPayment.amount.total, .currency, .channel.key. webhook.verify(secret, payload, headers).

## Production rollout (2026-12-14)
- PR #1 merged (2eee5aa). Prod backend = Cloud Run `dragongemma-back` (see saju-db-split), auto-deploy on push.
- PR #5 (d9a4474): env.yaml PAYMENT_PROVIDER=portone + store id + **KPN test channel** key. Reason: PG review
  requires a working payment window on the live site. No real money; goods are delivered against test payments.
- Secrets: DRAGONGEMMA_PORTONE_API_SECRET (store-level, same for test/live; rotated 2026-12-24, see below), DRAGONGEMMA_PORTONE_WEBHOOK_SECRET v2 (v3 = live since 2026-12-24).
- **Webhook secret is per console mode.** v1 was the "V2 실연동" secret → test webhooks 400 NO_MATCHING_SIGNATURE.
  v2 = "V2 테스트" secret; rolled revision 00007 (`gcloud run services update --update-secrets ...:latest`).
  Resent webhook 11:23 UTC → 200, order 9a38fe48 unchanged (no duplicate). Documented in env.yaml (PR #7).
- Console: webhook URL registered in both "V2 테스트" and "V2 실연동" tabs:
  https://dragongemma-back-nxphe5tmeq-an.a.run.app/api/v1/payments/portone/webhook
  Payment list = 통합 조회 → 통합 결제 (filter must include test payments); resend = "웹훅 일괄 재발송".
- Prod E2E: talisman + saju paid via KPN window (browser confirm 200), webhook 200.
- Gemini 503 (high demand) made a paid report fall back → PR #6: LLM_TRANSIENT_RETRIES 2, backoff 1.0s;
  fixed worst_case_seconds to sum growing backoff (backoff×n); tests now load deploy/env.yaml.

## PG switch KPN → KICC (2026-12-15)
- User moved the PG to KICC and replaced PORTONE_CHANNEL_KEY in back/.env. PR #9 (9bf6855):
  env.yaml channel key → KICC key (…ee5c) + comments; auto-deploy → revision dragongemma-back-00009.
- Store ID, API secret, webhook secret unchanged (.env == Secret Manager, hash-checked).
- PortOne API (GET /payments-by-cursor) shows the channel: pgProvider **KICC_V2, type TEST**
  → the "V2 테스트" webhook secret in prod stays correct.
- Prod E2E on KICC: talisman 3,000원 + saju 1,000원 → PortOne PAID, webhook 200 ×2 each,
  confirm 200, DB status paid; saju report source=llm (3,422 chars, shown ~14s after payment;
  the 409s while polling are the "still generating" response, not errors).
- Old KPN-channel payments are now refused by the channel check (intended).
- Front comments (portone.ts, PayButton, TalismanCheckout) and back comments still say "KPN" — wording only.
- KICC docs page (developers.portone.io/opi/ko/integration/pg/v2/kicc) returned 404; KICC-specific
  field requirements unverified, but CARD + uuid-hex paymentId worked in test.

## Live switch (2026-12-24)
- **API secret was dead**: the 12-14 secret (v1) started returning 401 UNAUTHORIZED after 12-23 (re-issued in the
  console). User issued a new one → .env; uploaded from .env without printing as Secret Manager **v2** (user also
  added an identical **v3**; same hash, no newline/BOM). Cloud Run binds `:latest` at instance start, so a new
  revision was rolled (`gcloud run services update --update-labels portone-api-secret=v2` → **00012**).
  Note: the app does not strip secrets — a trailing newline breaks auth; v1 was 80 bytes with no newline.
  PowerShell `Read-Host` + pasting several lines at once fed the next command line in as the secret; the working
  route was reading the value from `.env` (or the Secret Manager console "새 버전").
- **New live channel** `…b846` (Dragongemma_real, KICC_V2, **MID IM000585**). The earlier live channel `…bb71`
  (MID T0022850) failed with R200 "등록되지 않은 가맹점" on 12-21 and is no longer used.
- Local check (back/.env on `…b846`, local server writes to the prod DB): real 1,000원 card payment → PortOne PAID
  LIVE, confirm 200, DB paid + paid_at, report llm; cancelled in the console (CANCELLED 12:02:33Z).
- Webhook secret: user put the "V2 실연동" secret in .env and uploaded it as **v3** (hash = .env).
- PR #15 (merge b4c9ec2): env.yaml `PORTONE_CHANNEL_KEY` → `…b846` + comments → CI deploy → revision **00013**.
- Prod E2E (order 0819c9c3, 2026-12-24 12:15–12:17Z): orders 200 → **webhook 200 ×2 (live secret verified)** →
  confirm 200 → DB paid, paid_at = PortOne paidAt, report llm; 409s = report still generating.
- From now on test-channel payments are refused (channel check). Roll back = test key `…ee5c` + "V2 테스트"
  webhook secret together.
- The server handles only Transaction.Paid webhooks; a cancellation does not change the DB status (stays `paid`).
  Refund evidence lives in PortOne/KICC. Both live test orders (e37fbd8e, 0819c9c3) will be archived as `paid`.
- Prod front: www.dragongemma.com (terms/privacy show KICC wording, real business info).

## Refund blocked: KICC C043 (2026-12-24)
- Live payments today (all SHINHAN card): saju e37fbd8e 1,000 cancelled OK (12:02Z), saju 0819c9c3 1,000
  cancelled OK (12:23Z), talisman 8c458c77 3,000 paid 12:24:48Z → console cancel fails:
  "[C043] 취소가능액부족[가맹점관리자-취소가능금액조회확인 요망]".
- Meaning: KICC only cancels up to the merchant's cancellable balance (unsettled funds it holds). A brand-new
  MID with 5,000 approved / 2,000 cancelled had less than 3,000 cancellable. Exact KICC formula (fees? new-merchant
  cap?) is not public — ask KICC (error list: 02-368-0780). Common fix: deposit the cancel amount to a KICC virtual
  account, then cancel; or cancel later once balance accrues (mind card cancel deadlines).
- Not our code/PortOne config. Ties to the contract's fund-holding clause.
- Risk: early on, real customer refunds can hit the same error. Refunds are manual in the console anyway —
  get the KICC procedure before it is needed.

## Next steps
1. User: talisman 8c458c77 refund via KICC (C043 above); ask KICC for the new-merchant cancel limit + procedure.
2. Deferred review items: #4 revenue events double-count on refresh; #7 store_id not checked.
3. If Gemini 503 fallbacks recur: consider a fallback model on 503 (retries alone won't cover long spikes).
4. Optional: disable API secret v1 (dead) in Secret Manager; reflect cancellations in DB (refund webhook) if needed.
5. Optional: rename dev docs dir (portone-kpn) — content is KICC now.
