"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, bff } from "@/lib/http/browser";
import { PAYMENT_STUB_NOTICE } from "@/lib/config/payment-mode";
import {
  buildPaymentRequest,
  requestCardPayment,
  type PortOneCheckout,
} from "@/lib/payment/portone";
import { SAJU_EVENT, SAJU_PRODUCT_ID } from "@/shared/analytics/events";
import { REPORT_PRODUCT_NAME } from "@/shared/legal/product";
import { NoticeDialog } from "@/shared/ui";
import type { BirthInput } from "../model/types";
import { trackSaju } from "../model/analytics";
import { secondsSince } from "../model/analytics-context";
import { fromBirthInput } from "../services/wire";

/**
 * 유료 리포트 CTA. 결제 방식은 **서버가 정한다** — 주문 생성 응답의 `checkout`.
 *
 * - **포트원**(`checkout` 있음): 포트원 결제창(KICC 카드) → 완료 페이지
 *   `/saju/pay/complete`(`PayCompleteScreen`)가 서버 승인 → `/saju/reports/{token}`
 * - **스텁**(`checkout` 없음, PG 계약 전): "결제 기능은 아직 미구현 중입니다." 팝업 →
 *   [확인] → 승인 스텁 → `/saju/reports/{token}`
 *
 * ## 주문을 먼저 만든다
 *
 * 금액과 주문번호는 **서버가 정한다.** 주문 id 가 곧 포트원 결제 id 다.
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
  checkout: PortOneCheckout | null;
}

interface PaymentConfirmed {
  access_token: string;
  ready: boolean;
}

/** 포트원 결제창이 돌아올 자리. */
const COMPLETE_PATH = "/saju/pay/complete";

type FailureStage = "order" | "checkout" | "confirm";

export function PayButton({ birth, amount, disabled = false }: PayButtonProps) {
  const router = useRouter();
  const [dialogOpen, setDialogOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  /** 이 화면에서 몇 번째 시도인가. 재시도가 실제로 쓰이는지 본다. */
  const attempts = useRef(0);
  /**
   * 이미 만든 주문. 다시 누르면 주문을 새로 만들지 않고 이것을 쓴다 — 포트원은 결제되지
   * 않은 결제 id 로 결제창을 다시 열 수 있고, 스텁 확정은 멱등이다. 새로 만들면 앞 주문이
   * 응답만 잃은 채 확정된 경우 그 리포트가 토큰을 잃는다.
   */
  const pendingOrder = useRef<OrderCreated | null>(null);
  /** 두 번 눌러도 한 번만 진행한다. */
  const inFlight = useRef(false);

  // 결제창으로 떠난 뒤 뒤로 가기로 돌아오면 브라우저가 이 페이지를 **얼어붙은 그대로**
  // (bfcache) 되살린다 — 로딩 중 상태라 버튼이 영영 눌리지 않는다. 그때 풀어 준다.
  useEffect(() => {
    function onPageShow(event: PageTransitionEvent) {
      if (!event.persisted) return;
      inFlight.current = false;
      setLoading(false);
    }
    window.addEventListener("pageshow", onPageShow);
    return () => window.removeEventListener("pageshow", onPageShow);
  }, []);

  function fail(err: unknown, stage: FailureStage, retryIndex: number) {
    trackSaju(SAJU_EVENT.paymentFailed, {
      failure_stage: stage,
      error_code: err instanceof ApiError ? err.code : "checkout_error",
      http_status: err instanceof ApiError ? err.status : 0,
      is_duplicate: err instanceof ApiError && err.status === 409,
      price_krw: amount,
      retry_index: retryIndex,
    });
    setError(
      err instanceof Error && err.message
        ? err.message
        : "리포트를 준비하지 못했습니다. 잠시 후 다시 시도해 주세요.",
    );
    setLoading(false);
    inFlight.current = false;
  }

  async function handleClick() {
    if (inFlight.current) return;
    inFlight.current = true;
    setError(null);
    setLoading(true);

    const retryIndex = attempts.current;
    attempts.current += 1;

    trackSaju(SAJU_EVENT.purchaseClicked, {
      price_krw: amount,
      product_id: SAJU_PRODUCT_ID,
      teaser_seconds: secondsSince("teaser_viewed"),
      retry_index: retryIndex,
    });

    let stage: FailureStage = "order";
    try {
      if (pendingOrder.current === null) {
        const created = await bff.post<OrderCreated>("/api/saju/orders", {
          birth: fromBirthInput(birth),
        });
        if (!created) throw new Error("주문을 만들지 못했습니다.");
        pendingOrder.current = created;
      }
      const order = pendingOrder.current;

      if (!order.checkout) {
        // 스텁 — 팝업의 [확인]이 결제를 대신한다.
        setLoading(false);
        inFlight.current = false;
        setDialogOpen(true);
        return;
      }

      stage = "checkout";
      trackSaju(SAJU_EVENT.checkoutOpened, {
        price_krw: order.amount,
        payment_method: "card",
        product_id: SAJU_PRODUCT_ID,
        retry_index: retryIndex,
      });
      const result = await requestCardPayment(
        buildPaymentRequest({
          checkout: order.checkout,
          paymentId: order.order_id,
          orderName: REPORT_PRODUCT_NAME,
          amount: order.amount,
          origin: window.location.origin,
          completePath: COMPLETE_PATH,
        }),
      );
      if (!result.ok) throw new Error(result.message);
      // 결제창이 완료 페이지로 이동시킨다. 로딩을 풀지 않는다 — 다시 누르지 않게.
    } catch (err) {
      fail(err, stage, retryIndex);
    }
  }

  const handleDismiss = useCallback(() => setDialogOpen(false), []);

  /** 스텁 모드의 [확인]. */
  async function handleStubConfirm() {
    const order = pendingOrder.current;
    if (inFlight.current || order === null) return;
    inFlight.current = true;
    setDialogOpen(false);
    setLoading(true);
    try {
      const confirmed = await bff.post<PaymentConfirmed>("/api/saju/payments/confirm", {
        order_id: order.order_id,
      });
      if (!confirmed) throw new Error("주문을 확정하지 못했습니다.");
      // `replace` — 뒤로 가기로 이 버튼에 돌아와 같은 주문을 다시 누르지 않게 한다.
      router.replace(`/saju/reports/${encodeURIComponent(confirmed.access_token)}`);
    } catch (err) {
      fail(err, "confirm", attempts.current - 1);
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
        {loading ? "결제를 준비하는 중…" : `${amount.toLocaleString("ko-KR")}원 결제하고 보기`}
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
        onConfirm={handleStubConfirm}
        onDismiss={handleDismiss}
      />
    </div>
  );
}
