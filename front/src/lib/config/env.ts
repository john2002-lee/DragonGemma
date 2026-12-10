/**
 * 서버 전용 환경 설정. 브라우저 번들에 들어가면 안 되므로 NEXT_PUBLIC_ 접두사를
 * 쓰지 않는다 — 백엔드 주소는 BFF 라우트와 서버 컴포넌트만 알면 된다.
 */

function required(name: string, fallback: string): string {
  const value = process.env[name];
  if (!value) {
    // 프로덕션에서 이 값이 비어 있으면 모든 SSR 호출이 조용히 localhost 를
    // 찾다가 실패한다 — "배포했는데 전부 network_error" 로만 보이고 원인은
    // 로그를 뒤져야 나온다. 기동 시점에 크게 알려서 그 탐색을 없앤다.
    if (process.env.NODE_ENV === "production") {
      console.error(
        `[config] ${name} 이 설정되지 않았습니다 — 프로덕션에서는 localhost 로 폴백하지 않아야 합니다.`,
      );
    }
    return fallback;
  }
  return value.replace(/\/+$/, "");
}

/**
 * 백엔드 주소를 어느 변수에서 읽을지.
 *
 * 2026-11-16 에 사주 백엔드를 SajuStock back 에서 떼어 냈다(`A_DragonGemma/back`).
 * 새 이름은 `SAJU_API_BASE_URL` 이고, 옛 이름 `STOCK_API_BASE_URL` 은 **폴백**으로만
 * 남긴다 — Vercel 의 env 를 바꾸기 전에 배포가 먼저 나가도 지금 백엔드를 그대로
 * 보게 하려는 것이다. 둘 다 없으면 새 이름으로 경고한다.
 */
export function apiBaseEnvName(env: Record<string, string | undefined>): string {
  if (env.SAJU_API_BASE_URL) return "SAJU_API_BASE_URL";
  if (env.STOCK_API_BASE_URL) return "STOCK_API_BASE_URL";
  return "SAJU_API_BASE_URL";
}

/**
 * FastAPI 베이스 URL. `/api/v1` 까지 포함한다.
 *
 * 로컬 기본값의 포트가 8001 인 것은 사주 백엔드의 로컬 포트다 — 주식 백엔드(8000)와
 * 나란히 띄울 수 있게 갈랐다 (`A_DragonGemma/back/docker-compose.yml`).
 */
export const API_BASE_URL = required(
  apiBaseEnvName(process.env),
  "http://localhost:8001/api/v1",
);

/**
 * mock ↔ real 전환 플래그.
 *
 * 목 데이터는 지우지 않는다 — 백엔드 없이 화면을 띄우는 데모·스크린샷·회귀 확인에
 * 계속 쓴다. `USE_MOCK=1` 이면 services 가 features/*\/model/mock.ts 를 돌려준다.
 */
export const USE_MOCK = process.env.USE_MOCK === "1";

/**
 * 일반 조회 타임아웃. 백엔드가 느릴 때 무한정 매달리지 않게 한다.
 * 변수 이름의 `STOCK_` 은 공유 백엔드 시절의 이름이다 — Vercel 설정과 맞물려 있어 그대로 둔다.
 */
export const API_TIMEOUT_MS = Number(process.env.STOCK_API_TIMEOUT_MS ?? 20_000);

