import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { toAdminUser, toDeleted, toOpsSnapshot } from "./mappers.ts";
import type { WireAdminUser, WireOpsSnapshot } from "./types.ts";

/**
 * 이 프런트는 2026-11-16 부터 **두 백엔드 중 하나**와 말한다.
 *
 *   분리 전 SajuStock back  주식 지표(커버리지·AI 판단 캐시·관심종목)를 함께 내려준다
 *   DragonGemma 사주 back   그 필드가 아예 없다
 *
 * Vercel 의 `SAJU_API_BASE_URL` 을 바꾸는 순간이 배포와 따로 오므로, 어느 쪽 응답이
 * 와도 화면이 깨지지 않아야 한다. 없는 필드를 `0` 으로 채우면 "적재율 0%"·"관심종목
 * 0건" 이라는 **거짓 숫자**가 되므로 `null` 로 두고 화면이 그 칸을 숨긴다.
 */

const TOKENS = {
  today: { calls: 1, input_tokens: 2, output_tokens: 3, reasoning_tokens: 4, cache_read_tokens: 0, total_tokens: 9 },
  month: { calls: 1, input_tokens: 2, output_tokens: 3, reasoning_tokens: 4, cache_read_tokens: 0, total_tokens: 9 },
  total: { calls: 1, input_tokens: 2, output_tokens: 3, reasoning_tokens: 4, cache_read_tokens: 0, total_tokens: 9 },
  by_model: [],
  started_on: "2026-11-16",
  last_used_at: null,
};

const BATCH = {
  name: "saju_purge",
  last_run_at: "2026-11-16T00:00:00+00:00",
  last_run_ok: true,
  attempted: 1,
  answered: 1,
  applied: 0,
  detail: null,
  last_failure_at: null,
  last_failure_detail: null,
};

const SAJU_OPS: WireOpsSnapshot = {
  batches: [BATCH],
  token_usage: TOKENS,
  generated_at: "2026-11-16T00:00:00+00:00",
};

const LEGACY_OPS: WireOpsSnapshot = {
  ...SAJU_OPS,
  calendar_covered: 10,
  fundamentals_covered: 20,
  market_cap_covered: 30,
  universe_size: 100,
  last_calendar_batch: null,
  last_fundamentals_batch: "2026-11-15T00:00:00+00:00",
  advice_cached: 1,
  advice_capacity: 256,
  advice_in_flight: 0,
  advice_max_concurrent: 4,
  advice_locked: true,
  rag_enabled: false,
};

describe("toOpsSnapshot", () => {
  test("사주 백엔드 응답에는 주식 지표가 없다 — stock 이 null 이다", () => {
    const ops = toOpsSnapshot(SAJU_OPS);

    assert.equal(ops.stock, null);
    assert.equal(ops.batches.length, 1);
    assert.equal(ops.batches[0].name, "saju_purge");
    assert.equal(ops.tokenUsage.total.totalTokens, 9);
    assert.equal(ops.generatedAt, SAJU_OPS.generated_at);
  });

  test("분리 전 백엔드 응답이면 주식 지표를 그대로 옮긴다", () => {
    const ops = toOpsSnapshot(LEGACY_OPS);

    assert.deepEqual(ops.stock, {
      calendarCovered: 10,
      fundamentalsCovered: 20,
      marketCapCovered: 30,
      universeSize: 100,
      lastCalendarBatch: null,
      lastFundamentalsBatch: "2026-11-15T00:00:00+00:00",
      adviceCached: 1,
      adviceCapacity: 256,
      adviceInFlight: 0,
      adviceMaxConcurrent: 4,
      adviceLocked: true,
      ragEnabled: false,
    });
  });

  test("배치·토큰 필드가 빠진 예전 응답도 빈 값으로 접는다", () => {
    const ops = toOpsSnapshot({ generated_at: "x" } as WireOpsSnapshot);

    assert.deepEqual(ops.batches, []);
    assert.equal(ops.tokenUsage.total.calls, 0);
    assert.equal(ops.tokenUsage.startedOn, null);
  });
});

const USER: WireAdminUser = {
  id: "u1",
  email: "a@b.c",
  name: "이름",
  image: null,
  role: "admin",
  email_verified: null,
  active_sessions: 2,
};

describe("toAdminUser", () => {
  test("관심종목·투자 성향 필드가 없으면 null 이다 (0 이 아니다)", () => {
    const user = toAdminUser(USER);

    assert.equal(user.watchlistCount, null);
    assert.equal(user.hasProfile, null);
    assert.equal(user.activeSessions, 2);
  });

  test("분리 전 백엔드가 주면 그대로 옮긴다", () => {
    const user = toAdminUser({ ...USER, watchlist_count: 3, has_profile: false });

    assert.equal(user.watchlistCount, 3);
    assert.equal(user.hasProfile, false);
  });
});

describe("toDeleted", () => {
  test("사주 백엔드는 테이블별 행 수를 준다", () => {
    assert.deepEqual(toDeleted({ deleted: { users: 1 } }), { users: 1 });
  });

  test("분리 전 백엔드의 두 숫자도 같은 모양으로 읽는다", () => {
    assert.deepEqual(toDeleted({ deleted_watchlist: 2, deleted_profiles: 1 }), {
      watchlist_items: 2,
      investor_profiles: 1,
    });
  });
});
