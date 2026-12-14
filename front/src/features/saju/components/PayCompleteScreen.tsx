"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ApiError, bff } from "@/lib/http/browser";
import { SUPPORT_EMAIL } from "@/lib/config/public";
import { parsePaymentRedirect } from "@/lib/payment/portone";
import { SAJU_EVENT, SAJU_PRODUCT_ID } from "@/shared/analytics/events";
import { identifyUser, trackRevenue } from "@/shared/analytics/track";
import { trackSaju } from "../model/analytics";
import { kstDate } from "../model/analytics-values";
import { Shaman } from "./Shaman";
import { ShamanDance } from "./ShamanDance";

/**
 * 포트원 결제창이 돌아오는 자리(`/saju/pay/complete`). 서버 **승인**을 받고 리포트로 보낸다.
 *
 * ## 결제창의 "성공" 은 결제 확인이 아니다
 *
 * 결제창이 돌아왔다는 것은 "결제창이 닫혔다" 는 뜻일 뿐이다. 결제됐는지는 서버가
 * 포트원에 직접 물어 금액·통화·채널까지 대조한 뒤에야 확정한다(백엔드
 * `payment_verification`). 그래서 이 화면은 결제창이 준 `paymentId` 를 서버에 넘길 뿐
 * 스스로 판단하지 않는다.
 *
 * 이 화면을 못 보고 떠나도 주문은 잃지 않는다 — 포트원 웹훅이 같은 승인을 태운다.
 *
 * ## 실패의 갈래
 *
 *  - **결제창 실패·취소**(쿼리에 `code`) — 승인을 부르지 않는다. 포트원 문구를 보인다.
 *  - **`needs_attention`** — 돈은 나갔는데 주문과 어긋난다. 사람이 대조한다(자동 환불 없음).
 *  - **503 확인 지연** — 결제됐는지 모른다. "다시 결제하지 말라" 고 말하고 재시도 버튼을 준다.
 *  - **그 밖** — 결제가 확인되지 않았다. 다시 시도할 수 있다.
 */

interface Confirmed {
  access_token: string;
  /** 저장된 리포트가 이미 있는지. 없으면 다음 화면이 폴링해 기다린다. */
  ready: boolean;
  amount: number;
}

interface Shown {
  message: string;
  needsAttention: boolean;
  /** 같은 결제를 다시 확인할 수 있는가(결제창 실패·잘못된 주소는 아니다). */
  retryable: boolean;
}

const NEEDS_ATTENTION_CODE = "saju_payment_needs_attention";

export function PayCompleteScreen() {
  const router = useRouter();
  const params = useSearchParams();
  const redirect = parsePaymentRedirect(params);
  const paymentId = redirect.kind === "confirm" ? redirect.paymentId : null;
  const [error, setError] = useState<Shown | null>(null);
  /** 승인을 **한 번만** 시작한다. Strict Mode 의 이펙트 재실행이 두 번 부르지 않게. */
  const started = useRef(false);
  const [retryKey, setRetryKey] = useState(0);

  useEffect(() => {
    if (paymentId === null) return;
    if (started.current) return;
    started.current = true;

    // 취소 플래그를 두지 않는다. 개발 모드 Strict Mode 는 이펙트를 정리 후 다시 돌리는데,
    // 두 번째 실행은 위 `started` 로 건너뛰므로 플래그가 있으면 첫 승인의 결과가 버려져
    // "확인 중" 에 멈춘다. 언마운트 뒤의 `setState`·`replace` 는 해가 없다.
    const startedAt = Date.now();
    bff
      .post<Confirmed>("/api/saju/payments/confirm", { order_id: paymentId })
      .then((data) => {
        if (!data?.access_token) throw new Error("빈 응답");

        // **매출이 확정되는 단 한 순간이다.** 서버가 포트원에 확인한 뒤에만 여기 온다.
        // 결제 id 는 싣지 않는다 — 주문 id 이자 토큰의 재료다.
        trackSaju(SAJU_EVENT.paymentConfirmed, {
          price_krw: data.amount,
          product_id: SAJU_PRODUCT_ID,
          confirm_elapsed_ms: Date.now() - startedAt,
          is_report_ready: Boolean(data.ready),
        });
        trackRevenue({ productId: SAJU_PRODUCT_ID, price: data.amount, quantity: 1 });
        const today = kstDate();
        identifyUser({
          setOnce: { first_purchased_at: today },
          set: { last_purchased_at: today, is_payer: true },
          add: { saju_purchase_count: 1, lifetime_revenue_krw: data.amount },
          preInsert: { report_tier_seen: "paid" },
        });

        // `replace` — 뒤로가기로 이 화면에 돌아와 승인을 다시 부르지 않게 한다.
        router.replace(`/saju/reports/${encodeURIComponent(data.access_token)}`);
      })
      .catch((err) => {
        const isApi = err instanceof ApiError;
        trackSaju(SAJU_EVENT.paymentFailed, {
          failure_stage: "confirm",
          error_code: isApi ? err.code : "network",
          http_status: isApi ? err.status : 0,
          is_duplicate: isApi && err.status === 409,
        });
        setError({
          message: isApi ? err.message : "결제 확인이 지연되고 있습니다. 다시 시도해 주세요.",
          needsAttention: isApi && err.code === NEEDS_ATTENTION_CODE,
          retryable: !(isApi && err.code === NEEDS_ATTENTION_CODE),
        });
        // 재시도를 허용한다 — 서버 승인은 멱등이라 두 번 처리되지 않는다.
        started.current = false;
      });
  }, [paymentId, router, retryKey]);

  // 결제창 실패·잘못된 주소는 **렌더에서 알 수 있는 사실**이다 — 이펙트를 기다리지 않는다.
  const shown: Shown | null =
    error ??
    (redirect.kind === "failed"
      ? { message: redirect.message, needsAttention: false, retryable: false }
      : redirect.kind === "invalid"
        ? { message: "결제 정보가 올바르지 않습니다.", needsAttention: false, retryable: false }
        : null);

  if (shown) {
    return (
      <div className="mx-auto max-w-md">
        <div role="alert" className="rounded-card bg-surface p-6 shadow-card sm:p-8">
          <Shaman
            expression={shown.needsAttention ? "concern" : "sad"}
            className="mx-auto mb-4 w-[150px] rounded-[16px] shadow-card-sm"
          />
          <p className="font-mono-kr text-xs tracking-[0.12em] text-wuxing-fire">
            {shown.needsAttention ? "확인 중" : "결제 미완료"}
          </p>
          <h1 className="mt-2 mb-3 font-display text-xl text-ink">
            {shown.needsAttention ? "담당자가 확인하고 있습니다" : "결제를 확인하지 못했습니다"}
          </h1>
          <p className="text-[14px] leading-relaxed text-ink-body">{shown.message}</p>

          {shown.needsAttention && (
            <p className="mt-3 text-[13.5px] leading-relaxed text-ink-body">
              문의사항이 있으시면{" "}
              {SUPPORT_EMAIL ? (
                <>
                  <a
                    href={`mailto:${SUPPORT_EMAIL}`}
                    className="text-gold-text underline underline-offset-2 hover:text-gold-text-strong"
                  >
                    {SUPPORT_EMAIL}
                  </a>
                  로 연락해 주시거나{" "}
                </>
              ) : null}
              <Link
                href="/support"
                className="text-gold-text underline underline-offset-2 hover:text-gold-text-strong"
              >
                고객센터
              </Link>
              로 알려 주세요.
            </p>
          )}

          {shown.retryable && paymentId !== null && (
            <button
              type="button"
              onClick={() => {
                setError(null);
                setRetryKey((k) => k + 1);
              }}
              className="mt-5 w-full rounded-pill bg-button-gradient px-6 py-3 text-[14px] font-bold text-on-primary shadow-cta"
            >
              다시 확인하기
            </button>
          )}

          <Link
            href="/saju"
            className="mt-3 block text-center text-[13px] text-muted-2 underline underline-offset-2 hover:text-gold-text-strong"
          >
            사주 입력으로 돌아가기
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-md">
      <div className="rounded-card bg-surface p-6 text-center shadow-card sm:p-8">
        <div className="flex justify-center">
          <ShamanDance width={120} />
        </div>
        <p className="mt-4 font-mono-kr text-xs tracking-[0.12em] text-gold-text">CONFIRMING</p>
        <h1 className="mt-2 font-display text-xl text-ink">결제를 확인하고 있네</h1>
        <p className="mt-2 text-[14px] leading-relaxed text-ink-body" role="status" aria-live="polite">
          확인이 끝나면 바로 풀이를 들려드리겠네. 이 창을 닫지 말고 잠시만 기다리시게.
        </p>
      </div>
    </div>
  );
}
