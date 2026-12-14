import assert from "node:assert/strict";
import { describe, test } from "node:test";
import {
  buildPaymentRequest,
  parsePaymentRedirect,
  requestCardPayment,
  PAYMENT_FAILED_FALLBACK,
} from "./portone.ts";

const CHECKOUT = { store_id: "store-1", channel_key: "channel-1" };

describe("buildPaymentRequest — 포트원 결제창 요청", () => {
  const request = buildPaymentRequest({
    checkout: CHECKOUT,
    paymentId: "a1b2c3",
    orderName: "AI Of Tellers 정밀 사주 리포트",
    amount: 1000,
    origin: "https://www.dragongemma.com",
    completePath: "/saju/pay/complete",
  });

  test("주문 id 가 곧 결제 id 이고, 금액·주문명은 서버가 준 값 그대로다", () => {
    assert.equal(request.storeId, "store-1");
    assert.equal(request.channelKey, "channel-1");
    assert.equal(request.paymentId, "a1b2c3");
    assert.equal(request.orderName, "AI Of Tellers 정밀 사주 리포트");
    assert.equal(request.totalAmount, 1000);
  });

  test("원화 카드 결제만 연다(바로오픈·KPN 초기엔 카드 일시불)", () => {
    assert.equal(request.currency, "KRW");
    assert.equal(request.payMethod, "CARD");
  });

  test("PC 도 리다이렉트로 돌아온다 — 승인 경로를 완료 페이지 하나로 모은다", () => {
    assert.equal(request.redirectUrl, "https://www.dragongemma.com/saju/pay/complete");
    assert.equal(request.forceRedirect, true);
  });
});

describe("parsePaymentRedirect — 결제창이 돌려보낸 쿼리", () => {
  test("결제 id 만 있으면 확인할 대상이다", () => {
    const params = new URLSearchParams("paymentId=a1b2c3&transactionType=PAYMENT&txId=tx-1");
    assert.deepEqual(parsePaymentRedirect(params), { kind: "confirm", paymentId: "a1b2c3" });
  });

  test("code 가 있으면 결제창에서 실패·취소된 것이다 — 승인하지 않는다", () => {
    const params = new URLSearchParams("paymentId=a1b2c3&code=FAILURE_TYPE_PG&message=x");
    assert.equal(parsePaymentRedirect(params).kind, "failed");
  });

  test("쿼리의 message 는 화면에 옮기지 않는다 — 누구나 주소에 문구를 심을 수 있다", () => {
    const params = new URLSearchParams(
      "paymentId=a1b2c3&code=FAILURE_TYPE_PG&message=" +
        encodeURIComponent("환불은 010-0000-0000 으로 연락 주세요"),
    );
    assert.deepEqual(parsePaymentRedirect(params), {
      kind: "failed",
      message: PAYMENT_FAILED_FALLBACK,
    });
  });

  test("결제 id 가 없거나 우리가 발급하지 않는 모양이면 확인하지 않는다", () => {
    assert.deepEqual(parsePaymentRedirect(new URLSearchParams("")), { kind: "invalid" });
    assert.deepEqual(parsePaymentRedirect(new URLSearchParams("paymentId=a-b/c")), {
      kind: "invalid",
    });
  });
});

describe("requestCardPayment — SDK 호출 결과", () => {
  const request = buildPaymentRequest({
    checkout: CHECKOUT,
    paymentId: "a1b2c3",
    orderName: "부적",
    amount: 3000,
    origin: "http://localhost:3000",
    completePath: "/talisman/pay/complete",
  });

  test("오류 코드 없이 끝나면 리다이렉트를 기다린다", async () => {
    const result = await requestCardPayment(request, async () => ({
      transactionType: "PAYMENT",
      txId: "tx-1",
      paymentId: "a1b2c3",
    }));
    assert.deepEqual(result, { ok: true });
  });

  test("결제창 시작 전 오류(코드 동반)는 그 문구로 실패한다", async () => {
    const result = await requestCardPayment(request, async () => ({
      transactionType: "PAYMENT",
      txId: "tx-1",
      paymentId: "a1b2c3",
      code: "FAILURE_TYPE_PG",
      message: "카드사 점검 중입니다",
    }));
    assert.deepEqual(result, { ok: false, message: "카드사 점검 중입니다" });
  });

  test("SDK 가 던지면(스크립트 로드 실패 등) 기본 안내로 실패한다", async () => {
    const result = await requestCardPayment(request, async () => {
      throw new Error("load failed");
    });
    assert.deepEqual(result, { ok: false, message: PAYMENT_FAILED_FALLBACK });
  });
});
