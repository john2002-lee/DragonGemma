import { apiPost } from "@/lib/api";
import { NextResponse } from "next/server";
import { toResponse } from "../../_helpers";

/**
 * 결제 승인 BFF — `{order_id}` 만 넘긴다(주문 id = 포트원 결제 id). 결제 여부는 백엔드가
 * 포트원에 직접 물어 확인한다(스텁 모드면 바로 완료).
 *
 * 리포트 생성은 승인 응답 뒤에서 돌므로 보통 금방 끝나지만, 타임아웃은 넉넉히 둔다.
 * 여기서 끊겨도 서버는 주문을 `paid` 로 두고 리포트를 저장하므로, 같은 요청을 다시
 * 보내면 저장된 것을 돌려준다.
 */

export const revalidate = 0;

const CONFIRM_TIMEOUT_MS = 180_000;

export async function POST(request: Request) {
  const body = await request.json().catch(() => null);
  if (body === null) {
    return NextResponse.json({ error: "요청 형식이 올바르지 않습니다." }, { status: 400 });
  }
  try {
    return NextResponse.json(
      await apiPost("/saju/payments/confirm", body, { timeoutMs: CONFIRM_TIMEOUT_MS }),
    );
  } catch (error) {
    return toResponse(error);
  }
}
