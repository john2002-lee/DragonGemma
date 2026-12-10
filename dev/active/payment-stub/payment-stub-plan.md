# 결제(토스페이먼츠) 제거 → "미구현" 팝업 + 결제된 것으로 간주

## Context
토스페이먼츠를 쓰지 않기로 했다. 결제 연동 코드는 걷어내고, 결제 버튼을 누르면 팝업
"결제 기능은 아직 미구현 중입니다." → [확인] → **결제가 끝난 것처럼 다음 단계가 그대로 이어지게** 한다.
나중에 다른 PG 로 결제를 붙일 자리는 주석(TODO)으로 남긴다.

대상 상품은 둘: **사주 유료 리포트**(1,000원), **부적 다운로드**(3,000원).

## 핵심 설계 — "주문은 유지, 승인만 스텁"
결제 뒤 단계가 요구하는 것은 `status="paid"` 인 주문 행 + 접근 토큰뿐이다(`payment_key` 는 아무도 안 읽음).
그래서 **주문 생성 → 승인 → 토큰으로 이동** 흐름은 그대로 두고, 승인 단계에서 토스 호출만 뺀다.

```
[결제 버튼] → 팝업 "결제 기능은 아직 미구현 중입니다." → [확인]
  → POST 주문 생성 (기존 그대로)
  → POST 승인 {order_id}  ← 토스 호출 없이 바로 paid 처리 (스텁)
  → 사주: /saju/reports/{token} (리포트 생성·폴링·추가질문·공유 그대로)
    부적: /talisman/orders/{token} (다운로드 그대로)
```
- 나중에 PG 를 붙일 때는 승인 스텁 자리에 PG 승인을 끼우면 된다 → 이 자리에 `TODO(payment)` 주석.
- 지운 토스 구현은 주석으로 복사해 두지 않고, **삭제 커밋 해시를 TODO 주석에 적어** git 에서 꺼내 보게 한다
  (주석 처리된 코드는 금방 낡고 lint·타입 검사도 못 받는다).
- DB 마이그레이션 없음. `payment_key` 는 nullable 이므로 `None` 으로 둔다(UNIQUE 충돌 없음).

## 백엔드 변경 (`back/`)
- **삭제**: `app/integrations/payment/` (toss.py, `__init__`), `config.py` 의 `toss_secret_key`,
  `.env.example`·`deploy/secret-keys.txt` 의 `TOSS_SECRET_KEY`, 문서(README, docs/api-spec.md) 의 토스 언급.
- **설정 플래그** `saju_payment_enabled`: 이름은 유지하고(엔드포인트·테스트 여러 곳에서 씀) 정의만
  `bool(saju_access_token_secret)` 로 바꾼다 → "주문을 받을 수 있는가". 주석으로 의미 명시. `main.py` 경고 문구 수정.
- **사주** `services/saju_order_service.py` `confirm_payment(order_id, repo, ask_llm)`:
  없음→404 / needs_attention→409 / 이미 paid→배달 / 그 외→`mark_paid(order, None)` 후 `_start_delivery`.
  `_provider()`·금액 대조·ambiguous 분기 삭제. `TODO(payment)` 주석.
- **부적** `services/talisman_order_service.py` `confirm_payment`: 같은 방식, `mark_paid(order, None, now)` (paid_at 필수 — 다운로드 기한 기준).
- **스키마** `SajuConfirmRequest`·`TalismanConfirmRequest` → `{order_id}` 만. 엔드포인트 경로는 유지(`/saju/payments/confirm`, `/talismans/payments/confirm`).
- **리포지토리** `mark_paid(..., payment_key: str | None)`.
- 응답 형태(`{access_token, ready}`, `{access_token}`) 불변.

## 프론트 변경 (`front/`)
- **새 팝업** `src/shared/ui/NoticeDialog.tsx` (shared/ui 에 모달이 없음): `role="dialog"` `aria-modal`, 열리면 [확인]에 포커스,
  문구는 prop. [확인]만 진행, Esc/배경 클릭은 닫기만(진행 안 함). 스타일은 기존 카드/CTA 클래스 재사용
  (`rounded-card bg-surface shadow-mockup`, `rounded-pill bg-button-gradient … shadow-cta`).
- **사주** `features/saju/components/PayButton.tsx`: 토스 SDK·결제수단 토글(카드/계좌이체)·`CHECKOUT_CONFIGURED`·테스트 안내 삭제.
  클릭 → 팝업 → 확인 → `bff.post("/api/saju/orders")` → `bff.post("/api/saju/payments/confirm", {order_id})` → `router.push(/saju/reports/{token})`.
  `PurchaseCard.tsx`: `sellable = config.enabled` 로 단순화("설정 누락" 분기 제거). 가격·청약철회 동의 체크박스·버튼 문구는 유지.
- **부적** `features/talisman/components/TalismanCheckout.tsx`: 같은 방식 → `/talisman/orders/{token}`.
- **BFF** `app/api/{saju,talismans}/payments/confirm/route.ts`: 본문을 `{order_id}` 로.
- **삭제**: `PaySuccessScreen`, `PayFailNotice`, `TalismanPaySuccess`, `/saju/pay/{success,fail}`·`/talisman/pay/{success,fail}` 페이지,
  `parseConfirmParams`(+테스트), `payment-mode.ts` 의 토스 전용 항목(`IS_TEST_PAYMENT`, `TEST_PAYMENT_NOTICE`, `CHECKOUT_CONFIGURED` 등, +테스트),
  `@tosspayments/tosspayments-sdk` 의존성, `NEXT_PUBLIC_TOSS_CLIENT_KEY`(env 예시·`public.ts`), `robots.ts` 의 `/saju/pay/` 줄,
  `legacy-paths.test.ts` 의 `/saju/pay/*` 항목.
- **분석 이벤트**: `purchase_clicked` 는 유지(구매 의사 측정). 실제 결제가 없으므로 `checkout_opened`·`payment_confirmed`·
  `trackRevenue` 는 호출하지 않는다(가짜 매출 방지) → 이벤트 정의는 남기고 호출부에 TODO. 이벤트 이름은 바꾸지 않는다.
- 유지: `redact.ts` 의 paymentKey 마스킹(개인정보 방어, 나중에 다시 필요), `NEXT_PUBLIC_APP_ORIGIN`(공유 링크가 씀).

## 손대지 않는 것 (보고만)
- 약관·개인정보처리방침·환불 문구(`(legal)/*`, `shared/legal/*`)의 결제 관련 문장 — 법적 문서라 별도 판단 필요.
- 커밋 안 된 기존 변경이 섞인 파일(saju_order_service.py, talisman.ts, env 예시 등) — 커밋 때 이번 변경만 고를 수 있는지 확인 후 보고.

## 테스트 (TDD)
- 백엔드: `test_saju_orders.py`·`test_talisman_orders.py` 의 `TestConfirmPayment` 를 스텁 기준으로 재작성
  (pending→paid·토큰 반환, paid_at 설정, 이미 paid 면 재처리 없음, needs_attention 409, 없는 주문 404, 결제 비활성 503),
  `test_saju_paywall.py` 플래그 조건 갱신, 토스 의존 픽스처(FakeProvider) 제거. 먼저 실패 확인 후 구현.
- 프론트: 삭제된 함수의 테스트 정리, `payment-mode.test.ts` 갱신.

## 검증
1. `back`: `uv run pytest` (DB 테스트는 TEST_DATABASE_URL 없어 스킵되는 기존 37건 제외) + ruff.
2. `front`: `npm test`, `npx tsc --noEmit`, `npm run lint`, `npm run build`.
3. 실동작: 로컬 back(:8000)+front(:3000) 띄워 브라우저에서
   - 사주: 티저 → 동의 체크 → 결제 버튼 → 팝업 문구 확인 → [확인] → `/saju/reports/{token}` 에서 리포트 생성 완료까지.
   - 부적: 구매 → 팝업 → [확인] → `/talisman/orders/{token}` → 다운로드 성공.
   - Esc 로 닫으면 아무 일도 없음.
   (로컬 back 이 운영과 같은 Supabase DB 를 쓰므로 검증 중 주문·리포트 행이 실제 DB 에 생긴다 — 사전 고지.)
4. code-reviewer 서브에이전트 리뷰 → 반영.
5. dev docs: `dev/active/payment-stub/` 3종 생성·갱신.
