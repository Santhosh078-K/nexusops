import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from "lucide-react";
import { cn } from "./GlassCard";
import { GlassButton } from "./GlassControls";

export function GlassModal({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  maxWidth = "max-w-lg",
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: string;
  children: React.ReactNode;
  footer?: React.ReactNode;
  maxWidth?: string;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 backdrop-blur-sm"
      style={{ backgroundColor: "var(--nx-overlay-bg)" }}
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        className={cn(
          "glass-panel-strong w-full rounded-2xl overflow-hidden nexus-page-enter",
          maxWidth
        )}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="px-5 py-4 border-b border-nx-border flex items-start justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-nx-text">{title}</h2>
            {description && <p className="text-xs text-nx-muted mt-0.5">{description}</p>}
          </div>
          <button
            onClick={onClose}
            className="p-1 rounded-lg text-nx-muted hover:text-nx-text hover:bg-nx-hover transition-colors"
            aria-label="Close modal"
          >
            <X size={16} />
          </button>
        </div>
        <div className="p-5 max-h-[75vh] overflow-y-auto text-nx-text">{children}</div>
        {footer && (
          <div className="px-5 py-3.5 border-t border-nx-border bg-nx-subtle flex items-center justify-end gap-2">
            {footer}
          </div>
        )}
      </div>
    </div>
  );
}

export function GlassDrawer({
  open,
  onClose,
  title,
  subtitle,
  children,
  widthClass = "max-w-lg",
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  subtitle?: string;
  children: React.ReactNode;
  widthClass?: string;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div
      className="fixed inset-0 z-50 flex justify-end backdrop-blur-sm"
      style={{ backgroundColor: "var(--nx-overlay-bg)" }}
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        className={cn(
          "glass-panel-strong h-full w-full flex flex-col border-l border-nx-border nexus-page-enter",
          widthClass
        )}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="px-5 py-4 border-b border-nx-border flex items-start justify-between gap-3 shrink-0">
          <div className="min-w-0">
            <h2 className="text-sm font-semibold text-nx-text truncate">{title}</h2>
            {subtitle && <p className="text-xs text-nx-muted mt-0.5 truncate">{subtitle}</p>}
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg text-nx-muted hover:text-nx-text hover:bg-nx-hover transition-colors"
            aria-label="Close drawer"
          >
            <X size={16} />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto p-5 text-nx-text">{children}</div>
      </div>
    </div>
  );
}

export function ConfirmDialog({
  open,
  title,
  message,
  confirmLabel = "Confirm",
  danger = false,
  loading = false,
  onCancel,
  onConfirm,
}: {
  open: boolean;
  title: string;
  message: string;
  confirmLabel?: string;
  danger?: boolean;
  loading?: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  return (
    <GlassModal
      open={open}
      onClose={onCancel}
      title={title}
      maxWidth="max-w-md"
      footer={
        <>
          <GlassButton variant="ghost" onClick={onCancel} disabled={loading}>
            Cancel
          </GlassButton>
          <GlassButton
            variant={danger ? "danger" : "primary"}
            onClick={onConfirm}
            loading={loading}
          >
            {confirmLabel}
          </GlassButton>
        </>
      }
    >
      <div className="flex items-start gap-3 text-xs text-nx-secondary leading-relaxed">
        <div
          className={cn(
            "p-2 rounded-xl shrink-0 border",
            danger ? "nx-badge-error" : "nx-badge-info"
          )}
        >
          <AlertTriangle size={16} />
        </div>
        <p className="pt-1">{message}</p>
      </div>
    </GlassModal>
  );
}

type ToastType = "success" | "error" | "info" | "warning";

interface ToastItem {
  id: string;
  type: ToastType;
  message: string;
}

const ToastContext = createContext<{
  pushToast: (message: string, type?: ToastType) => void;
}>({ pushToast: () => {} });

export function useToast() {
  return useContext(ToastContext);
}

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  const pushToast = useCallback((message: string, type: ToastType = "info") => {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    setToasts((prev) => [...prev.slice(-4), { id, type, message }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 3600);
  }, []);

  const iconMap = {
    success: <CheckCircle2 size={15} className="text-emerald-600 dark:text-emerald-400 shrink-0" />,
    error: <XCircle size={15} className="text-rose-600 dark:text-rose-400 shrink-0" />,
    warning: <AlertTriangle size={15} className="text-amber-600 dark:text-amber-400 shrink-0" />,
    info: <Info size={15} className="text-sky-600 dark:text-sky-400 shrink-0" />,
  };

  return (
    <ToastContext.Provider value={{ pushToast }}>
      {children}
      <div className="fixed bottom-4 right-4 z-[60] flex flex-col gap-2 pointer-events-none max-w-sm w-full px-4 sm:px-0">
        {toasts.map((t) => (
          <div
            key={t.id}
            className="glass-panel-strong pointer-events-auto rounded-xl px-3.5 py-2.5 flex items-center gap-2.5 text-xs text-nx-text nexus-page-enter"
          >
            {iconMap[t.type]}
            <span className="flex-1">{t.message}</span>
            <button
              onClick={() => setToasts((prev) => prev.filter((x) => x.id !== t.id))}
              className="text-nx-muted hover:text-nx-text"
              aria-label="Dismiss notification"
            >
              <X size={13} />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}
