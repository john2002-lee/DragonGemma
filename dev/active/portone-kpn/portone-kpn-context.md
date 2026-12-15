# portone-kpn context

Last Updated: 2026-12-15 (PG switched KPN → KICC test channel; prod E2E verified)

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
- Secrets: DRAGONGEMMA_PORTONE_API_SECRET (store-level, same for test/live), DRAGONGEMMA_PORTONE_WEBHOOK_SECRET v2.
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

## Next steps
1. When the KICC live channel is issued: env.yaml PORTONE_CHANNEL_KEY → live key AND upload the
   "V2 실연동" webhook secret as a new DRAGONGEMMA_PORTONE_WEBHOOK_SECRET version; push (auto-deploy);
   one real 1,000원 payment + refund to verify (test-channel payments will then be refused — intended).
2. Deferred review items: #4 revenue events double-count on refresh; #7 store_id not checked.
3. If Gemini 503 fallbacks recur: consider a fallback model on 503 (retries alone won't cover long spikes).
4. Legal pages / PG review docs still mention the old payment wording — review separately.
5. Optional: rename remaining "KPN" comments to KICC (front/back), and dev docs dir name (portone-kpn).
