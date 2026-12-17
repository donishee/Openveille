import { useEffect, useId, useRef, type ReactNode } from "react";
import { X } from "lucide-react";

interface ModalDialogProps {
  open: boolean;
  onClose: () => void;
  title: string;
  subtitle?: string;
  maxWidthClass?: string;
  children: ReactNode;
  footer?: ReactNode;
}

/**
 * Modale accessible fondée sur l'élément natif `<dialog>` (Modern Web Guidance) :
 * - Ouverture via `showModal()` (top-layer natif, inertie automatique, gestion Esc native, retour focus natif)
 * - Light-dismiss déclaratif `closedby="any"` + fallback pointerdown/pointerup pour Safari
 * - Zéro role="dialog"/aria-modal redondant et zéro `overflow: hidden` sur body
 */
export function ModalDialog({
  open,
  onClose,
  title,
  subtitle,
  maxWidthClass = "w-full max-w-2xl",
  children,
  footer,
}: ModalDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const pressedOutsideRef = useRef(false);

  useEffect(() => {
    const el = dialogRef.current;
    if (!el) return;

    if (open && !el.open) {
      el.showModal();
    } else if (!open && el.open) {
      el.close();
    }
  }, [open]);

  useEffect(() => {
    const el = dialogRef.current;
    if (!el) return;

    const handleClose = () => {
      el.returnValue = "";
      onClose();
    };
    el.addEventListener("close", handleClose);

    // Fallback Safari light-dismiss sans casser les sélections de texte drag-out
    const hasNativeClosedBy = "closedBy" in HTMLDialogElement.prototype;
    const isOutside = (e: PointerEvent) => {
      const r = el.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    const onPointerDown = (e: PointerEvent) => {
      if (!hasNativeClosedBy) pressedOutsideRef.current = isOutside(e);
    };
    const onPointerUp = (e: PointerEvent) => {
      if (!hasNativeClosedBy && pressedOutsideRef.current && isOutside(e)) {
        el.close();
      }
      pressedOutsideRef.current = false;
    };

    el.addEventListener("pointerdown", onPointerDown);
    el.addEventListener("pointerup", onPointerUp);
    return () => {
      el.removeEventListener("close", handleClose);
      el.removeEventListener("pointerdown", onPointerDown);
      el.removeEventListener("pointerup", onPointerUp);
    };
  }, [onClose]);

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      className={`ov-dialog ${maxWidthClass}`}
      {...({ closedby: "any" } as Record<string, string>)}
    >
      <div className="flex items-start justify-between gap-4 border-b border-slate-800 px-5 py-4 bg-slate-900/95 shrink-0">
        <div>
          <h1 id={titleId} className="text-base font-bold text-slate-100 leading-snug">
            {title}
          </h1>
          {subtitle && <p className="text-xs text-slate-400 mt-0.5">{subtitle}</p>}
        </div>
        <button
          type="button"
          onClick={() => dialogRef.current?.close()}
          aria-label="Fermer la fenêtre"
          className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-400 hover:bg-slate-800 hover:text-slate-100 transition-colors shrink-0"
        >
          <X className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>

      <div className="overflow-y-auto px-5 py-4 flex-1">{children}</div>

      {footer && (
        <div className="border-t border-slate-800 px-5 py-3 bg-slate-900/90 flex items-center justify-end gap-2 shrink-0">
          {footer}
        </div>
      )}
    </dialog>
  );
}
