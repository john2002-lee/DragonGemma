// Wire(snake_case) → 화면 타입 변환. **순수 함수만 둔다** — 네트워크를 모르므로
// `node --test` 로 바로 검증된다 (`mappers.test.ts`).
//
// ## 두 백엔드를 다 읽는다
//
// 2026-11-16 에 사주 백엔드(A_DragonGemma/back)를 SajuStock back 에서 떼어 냈다. 사주
// 백엔드는 주식 지표·관심종목·투자 성향을 모르므로 그 필드를 내려주지 않는다. 프런트가
// 어느 백엔드를 보는지는 Vercel 의 `SAJU_API_BASE_URL` 이 정하고, 그 값을 바꾸는 순간은
// 배포와 따로 온다 — 그래서 **둘 다** 읽는다. 없는 값은 `0` 이 아니라 `null` 이다.
// `0` 으로 채우면 "적재율 0%"·"관심종목 0건" 이라는 거짓 숫자가 화면에 뜬다.

import type {
  AdminUser,
  BatchStatus,
  OpsSnapshot,
  StockOpsMetrics,
  TokenTotals,
  TokenUsage,
  WireAdminUser,
  WireBatchStatus,
  WireOpsSnapshot,
  WireTokenTotals,
  WireTokenUsage,
} from "./types.ts";

export function toAdminUser(row: WireAdminUser): AdminUser {
  return {
    id: row.id,
    email: row.email,
    name: row.name,
    role: row.role,
    emailVerified: row.email_verified,
    watchlistCount: row.watchlist_count ?? null,
    hasProfile: row.has_profile ?? null,
    activeSessions: row.active_sessions,
  };
}

const NO_TOKENS: TokenTotals = {
  calls: 0,
  inputTokens: 0,
  outputTokens: 0,
  reasoningTokens: 0,
  cacheReadTokens: 0,
  totalTokens: 0,
};

function toTotals(raw: WireTokenTotals | undefined): TokenTotals {
  if (!raw) return NO_TOKENS;
  return {
    calls: raw.calls ?? 0,
    inputTokens: raw.input_tokens ?? 0,
    outputTokens: raw.output_tokens ?? 0,
    reasoningTokens: raw.reasoning_tokens ?? 0,
    cacheReadTokens: raw.cache_read_tokens ?? 0,
    totalTokens: raw.total_tokens ?? 0,
  };
}

function toTokenUsage(raw: WireTokenUsage | undefined): TokenUsage {
  return {
    today: toTotals(raw?.today),
    month: toTotals(raw?.month),
    total: toTotals(raw?.total),
    byModel: (raw?.by_model ?? []).map((row) => ({
      model: row.model,
      totals: toTotals(row.totals),
    })),
    startedOn: raw?.started_on ?? null,
    lastUsedAt: raw?.last_used_at ?? null,
  };
}

function toBatch(batch: WireBatchStatus): BatchStatus {
  return {
    name: batch.name,
    lastRunAt: batch.last_run_at,
    lastRunOk: batch.last_run_ok,
    attempted: batch.attempted,
    answered: batch.answered,
    applied: batch.applied,
    detail: batch.detail,
    lastFailureAt: batch.last_failure_at,
    lastFailureDetail: batch.last_failure_detail,
  };
}

/**
 * 주식 지표 한 벌. **모집단(`universe_size`) 하나로 판정한다** — 분리 전 백엔드는 그
 * 필드를 항상 주고, 사주 백엔드는 절대 주지 않는다. 필드마다 따로 보면 반쪽만 있는
 * 응답을 반쪽 화면으로 그리게 된다.
 */
function toStockMetrics(raw: WireOpsSnapshot): StockOpsMetrics | null {
  if (raw.universe_size === undefined) return null;
  return {
    calendarCovered: raw.calendar_covered ?? 0,
    fundamentalsCovered: raw.fundamentals_covered ?? 0,
    marketCapCovered: raw.market_cap_covered ?? 0,
    universeSize: raw.universe_size,
    lastCalendarBatch: raw.last_calendar_batch ?? null,
    lastFundamentalsBatch: raw.last_fundamentals_batch ?? null,
    adviceCached: raw.advice_cached ?? 0,
    adviceCapacity: raw.advice_capacity ?? 0,
    adviceInFlight: raw.advice_in_flight ?? 0,
    adviceMaxConcurrent: raw.advice_max_concurrent ?? 0,
    adviceLocked: raw.advice_locked ?? false,
    ragEnabled: raw.rag_enabled ?? false,
  };
}

export function toOpsSnapshot(raw: WireOpsSnapshot): OpsSnapshot {
  return {
    stock: toStockMetrics(raw),
    // 목록이 비어 있을 수 있다 — 아직 마이그레이션 전인 DB 나 배치가 한 번도 돌지
    // 않은 상태다. 화면이 그 둘을 구분해 말한다.
    batches: (raw.batches ?? []).map(toBatch),
    tokenUsage: toTokenUsage(raw.token_usage),
    generatedAt: raw.generated_at,
  };
}

/** `DELETE /admin/users/{id}` 응답. 사주 백엔드와 분리 전 백엔드의 모양이 다르다 */
export interface WireDeleteResult {
  /** 사주 백엔드: 테이블별 삭제 행 수 */
  deleted?: Record<string, number>;
  /** 분리 전 백엔드 */
  deleted_watchlist?: number;
  deleted_profiles?: number;
}

/** 어느 모양이 와도 `{ 테이블: 행 수 }` 로 읽는다 */
export function toDeleted(raw: WireDeleteResult): Record<string, number> {
  if (raw.deleted) return { ...raw.deleted };
  return {
    watchlist_items: raw.deleted_watchlist ?? 0,
    investor_profiles: raw.deleted_profiles ?? 0,
  };
}
