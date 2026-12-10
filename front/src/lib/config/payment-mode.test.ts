import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { PAYMENT_STUB_NOTICE } from "./payment-mode.ts";

describe("PAYMENT_STUB_NOTICE — 결제 버튼이 띄우는 안내", () => {
  test("요청받은 문구 그대로다", () => {
    assert.equal(PAYMENT_STUB_NOTICE, "결제 기능은 아직 미구현 중입니다.");
  });
});
