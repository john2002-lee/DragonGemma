import { Suspense } from "react";
import { PayCompleteScreen } from "@/features/saju";
import type { Metadata } from "next";

/**
 * `/saju/pay/complete` — 포트원 결제창이 돌려보내는 자리(PC·모바일 모두, `forceRedirect`).
 *
 * 이 화면이 서버 승인을 부른다. 서버가 포트원에 직접 물어 확인한 뒤에야 리포트가 열린다.
 *
 * `useSearchParams` 를 쓰는 클라이언트 컴포넌트라 `<Suspense>` 로 감싼다 —
 * Next 16 은 그러지 않으면 빌드에서 막는다.
 */

export const metadata: Metadata = {
  title: "결제 확인",
  robots: { index: false, follow: false },
};

export default function SajuPayCompletePage() {
  return (
    <main className="mx-auto w-full max-w-2xl px-5 py-10 sm:px-6 sm:py-14">
      <Suspense fallback={null}>
        <PayCompleteScreen />
      </Suspense>
    </main>
  );
}
