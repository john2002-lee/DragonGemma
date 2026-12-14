# portone-kpn context

Last Updated: 2026-12-14 (implementation done, awaiting test-channel keys)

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
