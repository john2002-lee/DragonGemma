"use client";

import { useRouter } from "next/navigation";
import { useCallback, useRef, useState } from "react";
import { ApiError, bff } from "@/lib/http/browser";
import { PAYMENT_STUB_NOTICE } from "@/lib/config/payment-mode";
import { SAJU_EVENT, SAJU_PRODUCT_ID } from "@/shared/analytics/events";
import { NoticeDialog } from "@/shared/ui";
import type { BirthInput } from "../model/types";
import { trackSaju } from "../model/analytics";
import { secondsSince } from "../model/analytics-context";
import { fromBirthInput } from "../services/wire";

/**
 * 유료 리포트 CTA. **지금은 PG 연동이 없다**(`lib/config/payment-mode`).
 *
 * 누르면 "결제 기능은 아직 미구현 중입니다." 팝업이 뜨고, [확인]을 누르면 결제가 끝난
 * 것으로 보고 이어 간다:
 *
 *   주문 생성(`/api/saju/orders`) → 승인 스텁(`/api/saju/payments/confirm`) →
 *   `/saju/reports/{token}` (리포트 생성·폴링·추가 질문·공유는 원래 흐름 그대로)
 *
 * ## 주문을 먼저 만든다
 *
 * 금액과 주문번호는 **서버가 정한다.** PG 를 다시 붙여도 이 순서는 그대로다.
 *
 * TODO(payment): PG 를 붙이면 [확인] 자리에서 PG 결제창을 열고(금액은 주문이 준 값),
 * 성공 페이지에서 승인을 부른 뒤 `/saju/reports/{token}` 으로 보낸다. 그때
 * `SAJU_EVENT.checkoutOpened` · `paymentConfirmed` · `trackRevenue` 도 되살린다 —
 * 결제가 없는 지금 쏘면 가짜 매출이 쌓인다. 토스 구현은 커밋 `c9630a9` 의 이 파일과
 * `PaySuccessScreen` 에 있다.
 */

export interface PayButtonProps {
  birth: BirthInput;
  amount: number;
  /**
   * 눌리지 않게 막는다. 지금 이걸 쓰는 곳은 청약철회 동의 전의 구매 카드다
   * (`PurchaseCard`) — 동의를 받기 전에 진행되면 그 동의는 형식이 된다.
   */
  disabled?: boolean;
}

interface OrderCreated {
  order_id: string;
  amount: number;
}

interface PaymentConfirmed {
  access_token: string;
  ready: boolean;
}

export function PayButton({ birth, amount, disabled = false }: PayButtonProps) {
  const router = useRouter();
  const [dialogOpen, setDialogOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  /** 이 화면에서 몇 번째 시도인가. 재시도가 실제로 쓰이는지 본다. */
  const attempts = useRef(0);
  /**
   * 이미 만든 주문. 확정 단계에서 실패한 뒤 다시 누르면 주문을 새로 만들지 않고 이것을
   * 다시 확정한다 — 확정은 멱등이라(이미 `paid` 면 같은 토큰) 응답만 잃은 경우에도
   * 같은 리포트로 간다. 새로 만들면 앞 주문의 리포트는 토큰을 잃은 채 생성된다.
   */
  const pendingOrderId = useRef<string | null>(null);
  /** 키 반복 등으로 [확인]이 두 번 들어와도 한 번만 진행한다. */
  const inFlight = useRef(false);

  function handleClick() {
    setError(null);
    setDialogOpen(true);
  }

  const handleDismiss = useCallback(() => setDialogOpen(false), []);

  async function handleConfirm() {
    if (inFlight.current) return;
    inFlight.current = true;
    setDialogOpen(false);
    setLoading(true);

    const retryIndex = attempts.current;
    attempts.current += 1;

    trackSaju(SAJU_EVENT.purchaseClicked, {
      price_krw: amount,
      product_id: SAJU_PRODUCT_ID,
      teaser_seconds: secondsSince("teaser_viewed"),
      retry_index: retryIndex,
    });

    // 실패 이벤트가 **어느 칸에서** 났는지 말할 수 있어야 한다.
    let stage: "order" | "confirm" = "order";
    try {
      if (pendingOrderId.current === null) {
        const order = await bff.post<OrderCreated>("/api/saju/orders", {
          birth: fromBirthInput(birth),
        });
        if (!order) throw new Error("주문을 만들지 못했습니다.");
        pendingOrderId.current = order.order_id;
      }

      stage = "confirm";
      const confirmed = await bff.post<PaymentConfirmed>("/api/saju/payments/confirm", {
        order_id: pendingOrderId.current,
      });
      if (!confirmed) throw new Error("주문을 확정하지 못했습니다.");

      // `replace` — 뒤로 가기로 이 버튼에 돌아와 같은 주문을 다시 누르지 않게 한다.
      router.replace(`/saju/reports/${encodeURIComponent(confirmed.access_token)}`);
    } catch (err) {
      trackSaju(SAJU_EVENT.paymentFailed, {
        failure_stage: stage,
        error_code: err instanceof ApiError ? err.code : "checkout_error",
        http_status: err instanceof ApiError ? err.status : 0,
        is_duplicate: err instanceof ApiError && err.status === 409,
        price_krw: amount,
        retry_index: retryIndex,
      });
      setError(
        err instanceof ApiError
          ? err.message
          : "리포트를 준비하지 못했습니다. 잠시 후 다시 시도해 주세요.",
      );
      setLoading(false);
      inFlight.current = false;
    }
  }

  return (
    <div>
      <button
        type="button"
        onClick={handleClick}
        disabled={loading || disabled}
        className="w-full rounded-pill bg-button-gradient px-6 py-3.5 text-[15px] font-bold text-on-primary shadow-cta transition-opacity disabled:opacity-60"
      >
        {loading ? "리포트를 준비하는 중…" : `${amount.toLocaleString("ko-KR")}원 결제하고 보기`}
      </button>

      {error && (
        <p
          role="alert"
          className="mt-3 rounded-card-sm border border-hairline bg-surface-warm px-4 py-3 text-[13.5px] leading-relaxed text-wuxing-fire"
        >
          {error}
        </p>
      )}

      <NoticeDialog
        open={dialogOpen}
        message={PAYMENT_STUB_NOTICE}
        onConfirm={handleConfirm}
        onDismiss={handleDismiss}
      />
    </div>
  );
}
