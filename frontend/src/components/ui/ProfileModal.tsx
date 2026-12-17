import { useState } from "react";
import { ShieldCheck, UserCheck } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { type AnalystRole, useDeskStore } from "../../stores/useDeskStore";
import { ModalDialog } from "./ModalDialog";

export function ProfileModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const analystName = useDeskStore((s) => s.analystName);
  const analystRole = useDeskStore((s) => s.analystRole);
  const setAnalystProfile = useDeskStore((s) => s.setAnalystProfile);
  const pushToast = useDeskStore((s) => s.pushToast);

  const [name, setName] = useState(analystName);
  const [role, setRole] = useState<AnalystRole>(analystRole);

  const whoamiQuery = useQuery({
    queryKey: ["whoami"],
    enabled: open,
    queryFn: () => api.getWhoami(),
  });

  const handleSave = () => {
    setAnalystProfile(name, role);
    pushToast(`Profil actif : ${name.trim() || "Analyste SDAT"} (${role === "chief" ? "Chef de Service" : "Analyste"}).`, "success");
    onClose();
  };

  return (
    <ModalDialog
      open={open}
      onClose={onClose}
      title="Profil Opérateur SDAT (Sans login)"
      subtitle="Identifie vos cotations OTAN, propositions et validations dans le Journal d'Audit — auto-détecté via Tailscale si configuré."
      maxWidthClass="w-full max-w-md"
      footer={
        <>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-semibold text-slate-300 hover:bg-slate-800"
          >
            Annuler
          </button>
          <button
            type="button"
            onClick={handleSave}
            className="rounded-lg bg-sky-600 px-4 py-1.5 text-xs font-bold text-white hover:bg-sky-500"
          >
            Enregistrer le profil
          </button>
        </>
      }
    >
      <div className="space-y-4">
        {whoamiQuery.data?.via_tailscale && (
          <div className="rounded-xl border border-emerald-500/40 bg-emerald-950/30 p-3 text-xs text-emerald-200 flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>
              Identité Tailscale détectée automatiquement : <strong>{whoamiQuery.data.actor}</strong>
            </span>
          </div>
        )}

        <div className="space-y-1">
          <label htmlFor="sdat-analyst-name" className="text-xs font-semibold text-slate-300">
            Nom ou initiales de l&apos;opérateur
          </label>
          <input
            id="sdat-analyst-name"
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Ex: Insp. Hassan / A.M. (SDAT)"
            className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
          />
        </div>

        <div className="space-y-1.5">
          <span className="text-xs font-semibold text-slate-300 block">Rôle dans le circuit Revue de Presse</span>
          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              onClick={() => setRole("analyst")}
              className={`rounded-xl border p-3 text-left transition-colors ${
                role === "analyst"
                  ? "border-sky-500 bg-sky-500/15 text-sky-100"
                  : "border-slate-800 bg-slate-950 text-slate-400 hover:text-white"
              }`}
            >
              <UserCheck className="h-4 w-4 mb-1 text-sky-400" aria-hidden="true" />
              <div className="text-xs font-bold">Analyste</div>
              <div className="text-[10px] opacity-80">Cote OTAN &amp; propose à la Revue</div>
            </button>
            <button
              type="button"
              onClick={() => setRole("chief")}
              className={`rounded-xl border p-3 text-left transition-colors ${
                role === "chief"
                  ? "border-emerald-500 bg-emerald-500/15 text-emerald-100"
                  : "border-slate-800 bg-slate-950 text-slate-400 hover:text-white"
              }`}
            >
              <ShieldCheck className="h-4 w-4 mb-1 text-emerald-400" aria-hidden="true" />
              <div className="text-xs font-bold">Chef de Service</div>
              <div className="text-[10px] opacity-80">Valide ou écarte les dépêches SDAT</div>
            </button>
          </div>
        </div>
      </div>
    </ModalDialog>
  );
}
