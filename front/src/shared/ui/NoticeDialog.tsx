"use client";

import { useEffect, useId, useRef } from "react";

export interface NoticeDialogProps {
  readonly open: boolean;
  readonly message: string;
  readonly confirmLabel?: string;
  /** 대화상자의 접근성 이름. 문구 자체는 설명(`aria-describedby`)으로 읽힌다. */
  readonly label?: string;
  /** [확인]. 이것만 다음 단계로 진행한다. */
  readonly onConfirm: () => void;
  /** Esc · 바깥 클릭. 닫기만 하고 진행하지 않는다. */
  readonly onDismiss: () => void;
}

/**
 * 문구 하나와 [확인] 하나짜리 모달.
 *
 * `features/saju/components/NoticePopup` 은 일부러 모달이 아니다(화면을 막지 않는
 * 구석 알림). 이것은 **진행 전에 반드시 읽게 하는** 자리라 화면을 막는다 —
 * `aria-modal`, 열리면 [확인]에 포커스, Tab 이 밖으로 나가지 않고, 뒤 화면은
 * 스크롤되지 않는다. 닫히면 포커스를 열기 전 자리로 돌려준다.
 */
export function NoticeDialog({
  open,
  message,
  confirmLabel = "확인",
  label = "안내",
  onConfirm,
  onDismiss,
}: NoticeDialogProps) {
  const confirmRef = useRef<HTMLButtonElement>(null);
  const messageId = useId();

  useEffect(() => {
    if (!open) return;
    const previousFocus = document.activeElement as HTMLElement | null;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    confirmRef.current?.focus();

    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        onDismiss();
      } else if (event.key === "Tab") {
        // 누를 수 있는 것이 [확인] 하나뿐이다. 포커스를 거기 붙잡아 둔다.
        event.preventDefault();
        confirmRef.current?.focus();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = previousOverflow;
      previousFocus?.focus?.();
    };
  }, [open, onDismiss]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-6"
      // 배경에서 **누른** 경우만 닫는다. 문구를 드래그하다 배경에서 떼는 것은 닫기가 아니다.
      // preventDefault: mousedown 의 기본 동작(포커스 이동)이 닫힌 뒤 돌려준 포커스를 body 로 빼앗는다.
      onMouseDown={(event) => {
        if (event.target !== event.currentTarget) return;
        event.preventDefault();
        onDismiss();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={label}
        aria-describedby={messageId}
        className="w-full max-w-sm rounded-card bg-surface p-6 text-center shadow-mockup"
      >
        <p id={messageId} className="mb-5 text-[15px] font-semibold leading-relaxed text-ink">
          {message}
        </p>
        <button
          ref={confirmRef}
          type="button"
          onClick={onConfirm}
          className="w-full rounded-pill bg-button-gradient px-6 py-3 text-[15px] font-bold text-on-primary shadow-cta"
        >
          {confirmLabel}
        </button>
      </div>
    </div>
  );
}
