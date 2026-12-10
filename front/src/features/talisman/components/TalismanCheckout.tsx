"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useId, useRef, useState } from "react";
import { ApiError, bff } from "@/lib/http/browser";
import { PAYMENT_STUB_NOTICE } from "@/lib/config/payment-mode";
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
 * **지금은 PG 연동이 없다**(`lib/config/payment-mode`). 버튼을 누르면 "결제 기능은
 * 아직 미구현 중입니다." 팝업이 뜨고, [확인]을 누르면 결제가 끝난 것으로 보고 이어 간다:
 *
 *   주문 생성(`/api/talismans/orders`) → 승인 스텁(`/api/talismans/payments/confirm`) →
 *   `/talisman/orders/{token}` (다운로드는 원래 흐름 그대로)
 *
 * 금액과 주문번호는 **서버가 정한다.** PG 를 다시 붙여도 이 순서는 그대로다.
 *
 * TODO(payment): PG 를 붙이면 [확인] 자리에서 PG 결제창을 열고(금액·주문명은 주문이
 * 준 값), 성공 페이지에서 승인을 부른 뒤 `orderPath(token)` 으로 보낸다. 토스 구현은
 * 커밋 `c9630a9` 의 이 파일과 `TalismanPaySuccess` 에 있다.
 *
 * 사주 컴포넌트를 가져다 쓰지 않는다. 부적은 사주와 별개 상품이고, 사주 feature 를
 * 접을 때 이 화면이 함께 깨지면 안 된다(로또와 같은 규칙).
 */

interface OrderCreated {
  order_id: string;
  amount: number;
  order_name: string;
}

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
  /** 이미 만든 주문. 확정 실패 뒤 재시도는 이것을 다시 확정한다(확정은 멱등 — `PayButton` 주석). */
  const pendingOrderId = useRef<string | null>(null);
  /** 키 반복 등으로 [확인]이 두 번 들어와도 한 번만 진행한다. */
  const inFlight = useRef(false);

  function handlePay() {
    setError(null);
    setDialogOpen(true);
  }

  const handleDismiss = useCallback(() => setDialogOpen(false), []);

  async function handleConfirm() {
    if (inFlight.current) return;
    inFlight.current = true;
    setDialogOpen(false);
    setLoading(true);
    try {
      if (pendingOrderId.current === null) {
        const order = await bff.post<OrderCreated>("/api/talismans/orders", {
          talisman_id: item.id,
        });
        if (!order) throw new Error("주문을 만들지 못했습니다.");
        pendingOrderId.current = order.order_id;
      }

      const confirmed = await bff.post<PaymentConfirmed>("/api/talismans/payments/confirm", {
        order_id: pendingOrderId.current,
      });
      if (!confirmed) throw new Error("주문을 확정하지 못했습니다.");

      router.replace(orderPath(confirmed.access_token));
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "주문을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.",
      );
      setLoading(false);
      inFlight.current = false;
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
        onConfirm={handleConfirm}
        onDismiss={handleDismiss}
      />
    </div>
  );
}
