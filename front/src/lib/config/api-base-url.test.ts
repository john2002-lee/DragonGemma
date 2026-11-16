import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { apiBaseEnvName } from "./env.ts";

/**
 * 사주 백엔드가 SajuStock back 에서 떨어져 나오면서(2026-11-16) 주소 변수가
 * `STOCK_API_BASE_URL` → `SAJU_API_BASE_URL` 로 바뀐다. Vercel 의 env 를 바꾸기 전에
 * 배포가 먼저 나가도 깨지면 안 되므로 옛 이름을 **폴백**으로 읽는다.
 */
describe("apiBaseEnvName", () => {
  test("새 이름이 있으면 새 이름이 이긴다", () => {
    assert.equal(
      apiBaseEnvName({ SAJU_API_BASE_URL: "https://saju", STOCK_API_BASE_URL: "https://old" }),
      "SAJU_API_BASE_URL",
    );
  });

  test("새 이름이 없으면 옛 이름을 읽는다 (env 교체 전 배포)", () => {
    assert.equal(apiBaseEnvName({ STOCK_API_BASE_URL: "https://old" }), "STOCK_API_BASE_URL");
  });

  test("빈 문자열은 없는 것으로 본다", () => {
    assert.equal(
      apiBaseEnvName({ SAJU_API_BASE_URL: "", STOCK_API_BASE_URL: "https://old" }),
      "STOCK_API_BASE_URL",
    );
  });

  test("둘 다 없으면 새 이름으로 경고하게 한다", () => {
    assert.equal(apiBaseEnvName({}), "SAJU_API_BASE_URL");
  });
});
