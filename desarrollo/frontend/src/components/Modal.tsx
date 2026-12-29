import type { ReactNode } from "react";

interface ModalProps {
  title: string;
  children: ReactNode;
  actions: ReactNode;
  onClose?: () => void;
  labelledBy?: string;
}

export default function Modal({
  title,
  children,
  actions,
  onClose,
  labelledBy,
}: ModalProps) {
  return (
    <div className="modal-backdrop fixed inset-0 z-50 grid place-items-center p-4">
      <section
        aria-labelledby={labelledBy}
        aria-modal="true"
        className="w-full max-w-xl rounded-3xl border border-white/60 bg-white p-6 shadow-2xl dark:border-slate-700 dark:bg-slate-900 sm:p-8"
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            onClose?.();
          }
        }}
        role="dialog"
      >
        <h2
          className="mb-5 text-2xl font-black tracking-tight text-ink dark:text-white"
          id={labelledBy}
        >
          {title}
        </h2>
        <div className="text-slate-600 dark:text-slate-300">{children}</div>
        <div className="mt-7 flex flex-wrap justify-end gap-3">{actions}</div>
      </section>
    </div>
  );
}
