/**
 * 포트원 V2 결제창(KICC 카드). 사주·부적 결제 버튼과 결제 완료 화면이 함께 쓴다.
 *
 * ## 흐름
 *
 *   주문 생성(서버가 금액·주문 id·`checkout` 을 정한다)
 *   → `requestCardPayment` — 포트원 결제창
 *   → 결제창이 **언제나** 완료 페이지로 리다이렉트(`forceRedirect`)
 *   → 완료 페이지가 `parsePaymentRedirect` 로 쿼리를 읽고 서버 승인(`/payments/confirm`)
 *   → 서버가 포트원에 직접 물어 금액·통화·채널을 대조한 뒤 토큰을 준다
 *
 * ## 왜 PC 도 리다이렉트인가
 *
 * 모바일은 결제사 페이지로 이동하므로 리다이렉트가 필수다. PC 만 프로미스로 받으면
 * 승인 경로가 둘이 되고, 둘 중 하나만 고쳐지는 날이 온다. `forceRedirect` 로 하나로 모은다.
 *
 * ## 브라우저의 "성공" 은 아무 의미가 없다
 *
 * 결제 여부는 서버가 포트원 API 로 확인한다. 이 파일은 결제창을 열고 돌아온 값을 읽을
 * 뿐이고, 어떤 경우에도 스스로 "결제됨" 이라고 판단하지 않는다.
 */
import type { PaymentRequest, PaymentResponse } from "@portone/browser-sdk/v2";

/** 주문 생성 응답의 `checkout` — 서버가 준다. 둘 다 비밀이 아니다. */
export interface PortOneCheckout {
  store_id: string;
  channel_key: string;
}

export const PAYMENT_FAILED_FALLBACK = "결제가 완료되지 않았습니다. 다시 시도해 주세요.";

/** 우리가 발급하는 결제 id(= 주문 id, uuid hex)의 모양. PG 가 특수문자를 막아도 통과하도록 영문·숫자만 쓴다. */
const PAYMENT_ID = /^[A-Za-z0-9]{1,64}$/;

export interface PaymentRequestInput {
  checkout: PortOneCheckout;
  /** 주문 id. 그대로 포트원 결제 id 가 된다. */
  paymentId: string;
  orderName: string;
  amount: number;
  /** `window.location.origin`. 테스트가 넣을 수 있게 인자로 받는다. */
  origin: string;
  /** 결제창이 돌아올 경로(`/saju/pay/complete` 등). */
  completePath: string;
}

export function buildPaymentRequest(input: PaymentRequestInput): PaymentRequest {
  return {
    storeId: input.checkout.store_id,
    channelKey: input.checkout.channel_key,
    paymentId: input.paymentId,
    orderName: input.orderName,
    totalAmount: input.amount,
    currency: "KRW",
    payMethod: "CARD",
    redirectUrl: `${input.origin}${input.completePath}`,
    forceRedirect: true,
  };
}

export type CheckoutResult = { ok: true } | { ok: false; message: string };

type RequestPaymentFn = (request: PaymentRequest) => Promise<PaymentResponse | undefined>;

async function sdkRequestPayment(request: PaymentRequest) {
  // SDK 는 결제 버튼을 누를 때만 받는다 — 첫 화면 번들에 싣지 않는다.
  const PortOne = await import("@portone/browser-sdk/v2");
  return PortOne.requestPayment(request);
}

/**
 * 결제창을 연다. `{ ok: true }` 는 "결제 완료" 가 아니라 **완료 페이지로 이동 중**이라는
 * 뜻이다. 결제창을 열기 전에 난 오류만 여기서 실패로 돌아온다.
 */
export async function requestCardPayment(
  request: PaymentRequest,
  requestPayment: RequestPaymentFn = sdkRequestPayment,
): Promise<CheckoutResult> {
  try {
    const response = await requestPayment(request);
    if (response?.code) {
      return { ok: false, message: response.message || PAYMENT_FAILED_FALLBACK };
    }
    return { ok: true };
  } catch {
    return { ok: false, message: PAYMENT_FAILED_FALLBACK };
  }
}

export type PaymentRedirect =
  | { kind: "confirm"; paymentId: string }
  | { kind: "failed"; message: string }
  | { kind: "invalid" };

/**
 * 결제창이 완료 페이지에 붙여 준 쿼리(`paymentId`, 실패 시 `code`·`message`)를 읽는다.
 *
 * `code` 가 없다고 결제된 것은 아니다 — 확인할 **대상**일 뿐이고, 판단은 서버가 한다.
 *
 * 실패해도 쿼리의 `message` 는 화면에 옮기지 않는다. 주소는 누구나 만들 수 있어서,
 * 옮기면 우리 도메인에 임의 문구("환불은 010-… 로 연락")를 띄우는 피싱 통로가 된다.
 */
export function parsePaymentRedirect(params: URLSearchParams): PaymentRedirect {
  if (params.get("code")) {
    return { kind: "failed", message: PAYMENT_FAILED_FALLBACK };
  }
  const paymentId = params.get("paymentId");
  if (!paymentId || !PAYMENT_ID.test(paymentId)) return { kind: "invalid" };
  return { kind: "confirm", paymentId };
}
