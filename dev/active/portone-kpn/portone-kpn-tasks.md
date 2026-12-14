# portone-kpn tasks

- [x] back: settings (payment_provider, portone_*) + saju_payment_enabled 조건 (test first)
- [x] back: integrations/payment/portone.py lookup wrapper (test first, real SDK + MockTransport)
- [x] back: payment_verification verdict (test first)
- [x] back: saju confirm_payment portone 분기 (test first) + 응답에 amount
- [x] back: talisman confirm_payment portone 분기 (test first)
- [x] back: order created → checkout 필드
- [x] back: webhook endpoint (test first)
- [x] back: .env.example, deploy/env.yaml(stub), secret-keys.txt, docs
- [x] front: parsePaymentRedirect + requestCardPayment (test first)
- [x] front: PayButton / TalismanCheckout portone 분기
- [x] front: /saju/pay/complete, /talisman/pay/complete
- [x] front: robots disallow pay paths, redact paymentId/txId
- [x] verify: pytest 311 passed (+37 pre-existing DB errors), ruff check, front 377/377, tsc, lint, build
- [x] local E2E: fake-key portone (SDK call → error msg; complete page 503/retry/cancel), stub regression (talisman, saju)
- [x] code-reviewer → 반영 (#1 single-flight, #2 gateway cache, #3 BFF timeout, #5 bfcache, #6 no message echo, #8 comments, #9 webhook decode). 보류: #4 revenue dedupe, #7 store_id
- [x] 실제 테스트 채널 결제 E2E (2026-12-14: 부적 3,000원·사주 1,000원 — PortOne PAID·금액·채널 일치, 다운로드·리포트 생성 확인. 웹훅은 배포 후 확인)
