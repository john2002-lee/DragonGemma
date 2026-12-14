import { apiPost } from "@/lib/api";
import { NextResponse } from "next/server";
import { badRequest, toResponse } from "../../_helpers";

/**
 * 부적 결제 승인 BFF. 백엔드가 포트원에 결제를 조회하고(상한 `HTTP_TIMEOUT_SECONDS`=20초)
 * 그 결과를 돌려준다. 타임아웃을 그보다 길게 둔다 — 같으면 BFF 가 먼저 끊어 백엔드의
 * "다시 결제하지 마시고…"(503) 대신 연결 실패 문구가 뜬다.
 */

export const revalidate = 0;

const CONFIRM_TIMEOUT_MS = 60_000;

export async function POST(request: Request) {
  const body = await request.json().catch(() => null);
  if (body === null) return badRequest();
  try {
    return NextResponse.json(await apiPost("/talismans/payments/confirm", body, { timeoutMs: CONFIRM_TIMEOUT_MS }));
  } catch (error) {
    return toResponse(error);
  }
}
