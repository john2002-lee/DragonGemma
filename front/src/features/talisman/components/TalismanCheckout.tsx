"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { bff } from "@/lib/http/browser";
import { PAYMENT_STUB_NOTICE } from "@/lib/config/payment-mode";
import {
  buildPaymentRequest,
  requestCardPayment,
  type PortOneCheckout,
} from "@/lib/payment/portone";
import { NoticeDialog } from "@/shared/ui";
import {
  TALISMAN_DELIVERY_NOTE,
  TALISMAN_EFFICACY_NOTICE,
  TALISMAN_FORMAT_NOTE,
  TALISMAN_LICENSE_NOTE,
  TALISMAN_PRICE,
  TALISMAN_REFUND_LIMIT,
} from "@/shared/legal/talisman";
import type { TalismanItem } from "../model/catalog";
import { orderPath } from "../model/checkout";

/**
 * 부적 결제 패널 — 고지 · 동의 · 결제 버튼.
 *
 * 결제 방식은 **서버가 정한다** — 주문 생성 응답의 `checkout`(사주 `PayButton` 과 같은 규칙).
 *
 * - **포트원**: 포트원 결제창(KICC 카드) → `/talisman/pay/complete`(`TalismanPayComplete`)가
 *   서버 승인 → `/talisman/orders/{token}`
 * - **스텁**(PG 계약 전): "결제 기능은 아직 미구현 중입니다." 팝업 → [확인] → 승인 스텁 →
 *   `/talisman/orders/{token}`
 *
 * 금액·주문명·주문번호는 **서버가 정한다.** 주문 id 가 곧 포트원 결제 id 다.
 *
 * 사주 컴포넌트를 가져다 쓰지 않는다. 부적은 사주와 별개 상품이고, 사주 feature 를
 * 접을 때 이 화면이 함께 깨지면 안 된다(로또와 같은 규칙).
 */

interface OrderCreated {
  order_id: string;
  amount: number;
  order_name: string;
  checkout: PortOneCheckout | null;
}

/** 포트원 결제창이 돌아올 자리. */
const COMPLETE_PATH = "/talisman/pay/complete";

interface PaymentConfirmed {
  access_token: string;
}

const NOTES: readonly string[] = [
  TALISMAN_DELIVERY_NOTE,
  TALISMAN_EFFICACY_NOTICE,
  TALISMAN_LICENSE_NOTE,
];

export function TalismanCheckout({ item }: { item: TalismanItem }) {
  const router = useRouter();
  const [agreed, setAgreed] = useState(false);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const agreeId = useId();
  /** 이미 만든 주문. 다시 누르면 이것을 쓴다(사주 `PayButton` 의 같은 주석). */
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

  function fail(err: unknown) {
    setError(
      err instanceof Error && err.message
        ? err.message
        : "주문을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.",
    );
    setLoading(false);
    inFlight.current = false;
  }

  async function handlePay() {
    if (inFlight.current) return;
    inFlight.current = true;
    setError(null);
    setLoading(true);
    try {
      if (pendingOrder.current === null) {
        const created = await bff.post<OrderCreated>("/api/talismans/orders", {
          talisman_id: item.id,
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

      const result = await requestCardPayment(
        buildPaymentRequest({
          checkout: order.checkout,
          paymentId: order.order_id,
          orderName: order.order_name,
          amount: order.amount,
          origin: window.location.origin,
          completePath: COMPLETE_PATH,
        }),
      );
      if (!result.ok) throw new Error(result.message);
      // 결제창이 완료 페이지로 이동시킨다. 로딩을 풀지 않는다 — 다시 누르지 않게.
    } catch (err) {
      fail(err);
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
      const confirmed = await bff.post<PaymentConfirmed>("/api/talismans/payments/confirm", {
        order_id: order.order_id,
      });
      if (!confirmed) throw new Error("주문을 확정하지 못했습니다.");
      router.replace(orderPath(confirmed.access_token));
    } catch (err) {
      fail(err);
    }
  }

  return (
    <div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 text-[13px] leading-relaxed">
        <dt className="text-muted-3">상품명</dt>
        <dd className="text-ink-body">{item.name}</dd>
        <dt className="text-muted-3">가격</dt>
        <dd className="text-ink-body">{TALISMAN_PRICE.toLocaleString("ko-KR")}원 (부가세 포함)</dd>
        <dt className="text-muted-3">구성</dt>
        <dd className="text-ink-body">{TALISMAN_FORMAT_NOTE}</dd>
      </dl>

      <ul className="mt-3 list-disc space-y-1 pl-5 text-[12.5px] leading-relaxed text-muted">
        {NOTES.map((note) => (
          <li key={note}>{note}</li>
        ))}
        <li className="font-semibold text-ink-body">{TALISMAN_REFUND_LIMIT}</li>
      </ul>

      <label htmlFor={agreeId} className="mt-4 flex items-start gap-2 text-[13px] leading-relaxed text-ink-body">
        <input
          id={agreeId}
          type="checkbox"
          checked={agreed}
          onChange={(e) => setAgreed(e.target.checked)}
          className="mt-1 accent-[var(--color-gold-accent)]"
        />
        <span>
          위 내용과{" "}
          <Link href="/terms" className="underline underline-offset-2">
            이용약관
          </Link>
          ·
          <Link href="/refund" className="underline underline-offset-2">
            환불정책
          </Link>
          을 확인했습니다.
        </span>
      </label>

      <button
        type="button"
        onClick={handlePay}
        disabled={!agreed || loading}
        className="mt-4 w-full rounded-pill bg-button-gradient px-6 py-3.5 text-[15px] font-bold text-on-primary shadow-cta transition-opacity disabled:opacity-60"
      >
        {loading
          ? "주문을 처리하는 중…"
          : `${TALISMAN_PRICE.toLocaleString("ko-KR")}원 결제하고 받기`}
      </button>

      {error && (
        <p
          role="alert"
          className="mt-3 rounded-card-sm border border-hairline bg-surface px-4 py-3 text-[13.5px] leading-relaxed text-wuxing-fire"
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
