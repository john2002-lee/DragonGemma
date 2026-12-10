/**
 * 결제 방식. **지금은 PG(결제대행) 연동이 없다.**
 *
 * 토스페이먼츠 연동은 2026-12 에 걷어냈다. 결제 버튼은 이 문구를 팝업으로 띄우고,
 * [확인]을 누르면 결제가 끝난 것으로 보고 다음 단계(주문 → 승인 스텁 → 리포트·부적)를
 * 그대로 이어 간다. 승인 스텁은 백엔드 `confirm_payment` 가 맡는다.
 *
 * TODO(payment): PG 를 다시 붙일 때
 * - 결제 버튼(`features/saju/components/PayButton`, `features/talisman/components/TalismanCheckout`)의
 *   팝업 자리에서 PG 결제창을 열고, 돌아오는 성공 페이지에서 승인을 부른다.
 * - 클라이언트 키 · 테스트 결제 고지 · 결제창을 열 재료 판정은 이 파일에 있었다
 *   (`isTestPaymentKey`, `CHECKOUT_CONFIGURED` 등). 토스 구현은 커밋 `c9630a9` 의 이 파일과
 *   `/saju/pay/*` · `/talisman/pay/*` 페이지에 있다.
 */

/** 결제 버튼이 띄우는 안내. 사주·부적이 같은 말을 해야 하므로 한 곳에 둔다. */
export const PAYMENT_STUB_NOTICE = "결제 기능은 아직 미구현 중입니다.";
