import { AnimatePresence, motion } from "framer-motion";
import type { ReactNode } from "react";
import { useEffect } from "react";
import { cx, severityTone, statusTone } from "../lib/format";
import { useUi } from "../store/ui";
import { Icon, type IconName } from "./icons";

export function Spinner({ size = 14, className }: { size?: number; className?: string }) {
  return (
    <span
      className={cx("inline-block animate-spin rounded-full border border-line border-t-accent", className)}
      style={{ width: size, height: size }}
      role="status"
      aria-label="Loading"
    />
  );
}

export function SeverityBadge({ severity }: { severity: string }) {
  return (
    <span
      className={cx(
        "inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 font-mono text-3xs uppercase tracking-[0.1em]",
        severityTone[severity] ?? severityTone.low,
      )}
    >
      <span className="h-1 w-1 rounded-full bg-current" />
      {severity}
    </span>
  );
}

export function StatusBadge({ status, label }: { status: string; label?: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 font-mono text-3xs uppercase tracking-[0.12em]">
      <span
        className={cx(
          "h-1.5 w-1.5 rounded-full",
          status === "running" ? "animate-pulse2 bg-violet" : "bg-current",
        )}
      />
      <span className={statusTone[status] ?? "text-muted"}>{label ?? status}</span>
    </span>
  );
}

export function HealthRing({ value, size = 44 }: { value: number; size?: number }) {
  const radius = (size - 6) / 2;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference - (Math.max(0, Math.min(100, value)) / 100) * circumference;
  const tone = value >= 80 ? "#d7f45a" : value >= 55 ? "#f0b45a" : "#ff6a5f";
  return (
    <div className="relative grid place-items-center" style={{ width: size, height: size }}>
      <svg width={size} height={size} className="-rotate-90">
        <circle cx={size / 2} cy={size / 2} r={radius} stroke="#22262f" strokeWidth="3" fill="none" />
        <motion.circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          stroke={tone}
          strokeWidth="3"
          fill="none"
          strokeLinecap="round"
          strokeDasharray={circumference}
          initial={{ strokeDashoffset: circumference }}
          animate={{ strokeDashoffset: offset }}
          transition={{ duration: 0.9, ease: [0.16, 1, 0.3, 1] }}
        />
      </svg>
      <span className="absolute font-mono text-[10px] font-medium" style={{ color: tone }}>
        {Math.round(value)}
      </span>
    </div>
  );
}

export function Meter({ value, tone = "#d7f45a", height = 3 }: { value: number; tone?: string; height?: number }) {
  return (
    <div className="w-full overflow-hidden rounded-full bg-line" style={{ height }}>
      <motion.div
        className="h-full rounded-full"
        style={{ background: tone }}
        initial={{ width: 0 }}
        animate={{ width: `${Math.max(0, Math.min(100, value))}%` }}
        transition={{ duration: 0.6, ease: [0.16, 1, 0.3, 1] }}
      />
    </div>
  );
}

export function Empty({
  icon = "layers",
  title,
  body,
  action,
}: {
  icon?: IconName;
  title: string;
  body: string;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 border border-dashed border-line px-6 py-14 text-center">
      <span className="grid h-9 w-9 place-items-center border border-line bg-raised text-faint">
        <Icon name={icon} size={16} />
      </span>
      <div className="space-y-1">
        <p className="text-[13px] font-medium text-ink">{title}</p>
        <p className="max-w-sm text-[12px] leading-relaxed text-muted">{body}</p>
      </div>
      {action}
    </div>
  );
}

export function SectionTitle({
  kicker,
  title,
  actions,
}: {
  kicker?: string;
  title: string;
  actions?: ReactNode;
}) {
  return (
    <div className="flex items-end justify-between gap-3">
      <div className="min-w-0">
        {kicker && <p className="label mb-1">{kicker}</p>}
        <h2 className="truncate text-[15px] font-medium tracking-[-0.01em] text-ink">{title}</h2>
      </div>
      {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
    </div>
  );
}

export function KeyHint({ children }: { children: ReactNode }) {
  return (
    <kbd className="rounded-xs border border-line bg-canvas px-1 font-mono text-[9px] leading-4 text-faint">
      {children}
    </kbd>
  );
}

export function Modal({
  open,
  onClose,
  title,
  subtitle,
  children,
  width = 560,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  subtitle?: string;
  children: ReactNode;
  width?: number;
}) {
  useEffect(() => {
    if (!open) return;
    const handler = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [open, onClose]);

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          className="fixed inset-0 z-50 grid place-items-center bg-black/70 p-4 backdrop-blur-[2px]"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) onClose();
          }}
        >
          <motion.div
            role="dialog"
            aria-modal="true"
            aria-label={title}
            className="w-full border border-line bg-panel shadow-[0_30px_120px_-30px_rgba(0,0,0,0.9)]"
            style={{ maxWidth: width }}
            initial={{ opacity: 0, y: 14, scale: 0.985 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 8, scale: 0.99 }}
            transition={{ duration: 0.22, ease: [0.16, 1, 0.3, 1] }}
          >
            <header className="flex items-start justify-between gap-4 border-b border-line px-4 py-3">
              <div>
                <h2 className="text-[13.5px] font-medium text-ink">{title}</h2>
                {subtitle && <p className="mt-0.5 text-[11.5px] leading-relaxed text-muted">{subtitle}</p>}
              </div>
              <button className="btn btn-ghost btn-xs" onClick={onClose} aria-label="Close dialog">
                <Icon name="x" size={13} />
              </button>
            </header>
            <div className="px-4 py-4">{children}</div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

export function Toasts() {
  const toasts = useUi((state) => state.toasts);
  const dismiss = useUi((state) => state.dismiss);
  return (
    <div className="pointer-events-none fixed bottom-4 right-4 z-[60] flex w-[min(360px,calc(100vw-2rem))] flex-col gap-2">
      <AnimatePresence initial={false}>
        {toasts.map((toast) => (
          <motion.div
            key={toast.id}
            layout
            initial={{ opacity: 0, x: 28, scale: 0.98 }}
            animate={{ opacity: 1, x: 0, scale: 1 }}
            exit={{ opacity: 0, x: 20, scale: 0.98 }}
            transition={{ duration: 0.24, ease: [0.16, 1, 0.3, 1] }}
            className="pointer-events-auto border border-line bg-[#11141a] px-3 py-2.5 shadow-[0_18px_50px_-20px_rgba(0,0,0,0.9)]"
            role="status"
          >
            <div className="flex items-start gap-2.5">
              <span
                className={cx(
                  "mt-0.5 grid h-4 w-4 shrink-0 place-items-center rounded-full",
                  toast.kind === "error" && "bg-danger/15 text-danger",
                  toast.kind === "success" && "bg-accent/15 text-accent",
                  toast.kind === "warn" && "bg-warn/15 text-warn",
                  toast.kind === "info" && "bg-violet/15 text-violet",
                )}
              >
                <Icon name={toast.kind === "error" ? "alert" : toast.kind === "success" ? "check" : "bolt"} size={10} />
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-[12px] font-medium text-ink">{toast.title}</p>
                {toast.detail && <p className="mt-0.5 break-words text-[11.5px] leading-relaxed text-muted">{toast.detail}</p>}
              </div>
              <button
                className="text-faint transition-colors hover:text-ink"
                onClick={() => dismiss(toast.id)}
                aria-label="Dismiss notification"
              >
                <Icon name="x" size={11} />
              </button>
            </div>
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
}
