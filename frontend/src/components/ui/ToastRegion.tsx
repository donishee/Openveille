import { useEffect, useRef } from "react";
import { AlertCircle, AlertTriangle, CheckCircle2, Info, X } from "lucide-react";
import { useDeskStore } from "../../stores/useDeskStore";

const TONE_STYLES = {
  info: "border-sky-500/40 bg-slate-900/95 text-sky-100",
  success: "border-emerald-500/40 bg-slate-900/95 text-emerald-100",
  warning: "border-amber-500/40 bg-slate-900/95 text-amber-100",
  error: "border-rose-500/50 bg-slate-900/95 text-rose-100",
} as const;

const TONE_ICONS = {
  info: Info,
  success: CheckCircle2,
  warning: AlertTriangle,
  error: AlertCircle,
} as const;

/**
 * Région toast centralisée `aria-live="polite"`.
 * Utilise l'API Popover (`popover="manual"`) lorsqu'elle est disponible afin que les toasts
 * restent TOUJOURS visibles dans le top-layer, y compris par-dessus les modales `<dialog>`.
 */
export function ToastRegion() {
  const toasts = useDeskStore((s) => s.toasts);
  const dismissToast = useDeskStore((s) => s.dismissToast);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || typeof el.showPopover !== "function") return;
    try {
      if (toasts.length > 0 && !el.matches(":popover-open")) {
        el.showPopover();
      } else if (toasts.length === 0 && el.matches(":popover-open")) {
        el.hidePopover();
      }
    } catch {
      // Fallback fixed z-[100] déjà actif
    }
  }, [toasts.length]);

  return (
    <div
      ref={containerRef}
      role="status"
      aria-live="polite"
      className="ov-toast-layer fixed bottom-4 right-4 z-[100] flex flex-col gap-2 max-w-sm pointer-events-none"
      {...({ popover: "manual" } as Record<string, string>)}
    >
      {toasts.map((t) => {
        const Icon = TONE_ICONS[t.tone];
        return (
          <div
            key={t.id}
            className={`pointer-events-auto flex items-start gap-2.5 rounded-xl border px-3.5 py-2.5 shadow-xl backdrop-blur ${TONE_STYLES[t.tone]}`}
          >
            <Icon className="h-4 w-4 mt-0.5 shrink-0" aria-hidden="true" />
            <span className="text-xs leading-relaxed flex-1">{t.text}</span>
            <button
              type="button"
              onClick={() => dismissToast(t.id)}
              aria-label="Fermer la notification"
              className="text-slate-400 hover:text-slate-100 p-0.5"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        );
      })}
    </div>
  );
}
