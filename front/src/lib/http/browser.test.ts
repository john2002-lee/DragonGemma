import assert from "node:assert/strict";
import { afterEach, describe, test } from "node:test";
import { ApiError, bff } from "./browser.ts";

/**
 * 브라우저 → BFF 클라이언트의 전송 실패 문구.
 *
 * 서버에 닿지 못하면 fetch 는 브라우저마다 다른 영어 원문으로 실패한다
 * (Chrome "Failed to fetch", Safari "Load failed", Firefox "NetworkError …").
 * 호출부는 `ApiError.message` 를 화면에 그대로 띄우므로, 그 원문이 사용자에게
 * 보이면 안 된다.
 */

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

async function rejectionOf(promise: Promise<unknown>): Promise<unknown> {
  try {
    await promise;
  } catch (error) {
    return error;
  }
  assert.fail("expected the request to fail");
}

describe("bff transport failure", () => {
  for (const raw of ["Failed to fetch", "Load failed", "NetworkError when attempting to fetch resource."]) {
    test(`hides the browser's "${raw}" behind a Korean notice`, async () => {
      globalThis.fetch = async () => {
        throw new TypeError(raw);
      };

      const error = await rejectionOf(bff.post("/api/talismans/orders", {}));

      assert.ok(error instanceof ApiError);
      assert.equal(error.status, 0);
      assert.equal(error.code, "network_error");
      assert.equal(
        error.message,
        "서버에 연결하지 못했습니다. 인터넷 연결을 확인하신 뒤 다시 시도해 주세요.",
      );
    });
  }

  test("passes a caller's own abort through untouched", async () => {
    const controller = new AbortController();
    const abort = new DOMException("aborted", "AbortError");
    globalThis.fetch = async () => {
      controller.abort();
      throw abort;
    };

    const error = await rejectionOf(bff.get("/api/x", { signal: controller.signal }));

    assert.equal(error, abort);
  });
});
