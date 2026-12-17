import { useEffect, useState } from "react";
import { KeyRound, Lock, ShieldCheck, Unlock, UserCheck } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { type AnalystRole, useDeskStore } from "../../stores/useDeskStore";
import { ModalDialog } from "./ModalDialog";

export function ProfileModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const analystName = useDeskStore((s) => s.analystName);
  const analystRole = useDeskStore((s) => s.analystRole);
  const chiefPinRequired = useDeskStore((s) => s.chiefPinRequired);
  const setAnalystProfile = useDeskStore((s) => s.setAnalystProfile);
  const setServerActorState = useDeskStore((s) => s.setServerActorState);
  const pushToast = useDeskStore((s) => s.pushToast);

  const [name, setName] = useState(analystName);
  const [role, setRole] = useState<AnalystRole>(analystRole);
  const [pin, setPin] = useState("");
  const qc = useQueryClient();

  const whoamiQuery = useQuery({
    queryKey: ["whoami"],
    enabled: open,
    queryFn: () => api.getWhoami(),
  });

  useEffect(() => {
    if (open) {
      setName(analystName);
      setRole(analystRole);
      setPin("");
    }
  }, [open, analystName, analystRole]);

  useEffect(() => {
    if (whoamiQuery.data) {
      const serverRole: AnalystRole = whoamiQuery.data.role === "chief" ? "chief" : "analyst";
      const pinReq = Boolean(whoamiQuery.data.chief_pin_required);
      setServerActorState(serverRole, pinReq);
      setRole(serverRole);
    }
  }, [whoamiQuery.data, setServerActorState]);

  const pinProtected = whoamiQuery.data?.chief_pin_required ?? chiefPinRequired;

  const unlockMut = useMutation({
    mutationFn: () => api.unlockChiefMode(pin.trim(), name.trim() || undefined),
    onSuccess: (res) => {
      setAnalystProfile(name);
      setServerActorState("chief", true);
      setRole("chief");
      setPin("");
      qc.invalidateQueries({ queryKey: ["whoami"] });
      pushToast(`Mode Chef de Service déverrouillé (${res.session_hours}h).`, "success");
    },
    onError: (err: Error) => {
      pushToast(err.message || "Code PIN invalide.", "error");
    },
  });

  const lockMut = useMutation({
    mutationFn: () => api.lockChiefMode(),
    onSuccess: () => {
      setServerActorState("analyst", pinProtected);
      setRole("analyst");
      qc.invalidateQueries({ queryKey: ["whoami"] });
      pushToast("Mode Chef verrouillé — retour au profil Analyste.", "info");
    },
    onError: (err: Error) => {
      pushToast(err.message || "Erreur lors du verrouillage.", "error");
    },
  });

  const handleSave = () => {
    if (pinProtected) {
      setAnalystProfile(name);
      pushToast(
        `Opérateur enregistré : ${name.trim() || "Analyste SDAT"} (${analystRole === "chief" ? "Chef de Service" : "Analyste"}).`,
        "success"
      );
    } else {
      setAnalystProfile(name, role);
      pushToast(
        `Profil actif : ${name.trim() || "Analyste SDAT"} (${role === "chief" ? "Chef de Service" : "Analyste"}).`,
        "success"
      );
    }
    onClose();
  };

  return (
    <ModalDialog
      open={open}
      onClose={onClose}
      title="Profil Opérateur SDAT (Sans écran de login)"
      subtitle="Identifie vos cotations OTAN, propositions et validations dans le Journal d'Audit."
      maxWidthClass="w-full max-w-md"
      footer={
        <>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-semibold text-slate-300 hover:bg-slate-800"
          >
            Fermer
          </button>
          <button
            type="button"
            onClick={handleSave}
            className="rounded-lg bg-sky-600 px-4 py-1.5 text-xs font-bold text-white hover:bg-sky-500"
          >
            Enregistrer le nom
          </button>
        </>
      }
    >
      <div className="space-y-4">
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

        {pinProtected ? (
          <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-950/80 p-3.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-slate-300">Statut actuel vérifié par le serveur</span>
              {analystRole === "chief" ? (
                <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-bold text-emerald-300">
                  <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                  Chef de Service (actif)
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-full border border-sky-500/40 bg-sky-500/15 px-2.5 py-0.5 text-[11px] font-bold text-sky-300">
                  <UserCheck className="h-3.5 w-3.5" aria-hidden="true" />
                  Analyste SDAT
                </span>
              )}
            </div>

            {analystRole === "chief" ? (
              <div className="space-y-2">
                <p className="text-[11px] text-slate-400">
                  Vous pouvez valider/écarter les dépêches de la Revue SDAT et administrer les archives.
                </p>
                <button
                  type="button"
                  onClick={() => lockMut.mutate()}
                  disabled={lockMut.isPending}
                  className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs font-semibold text-amber-200 hover:bg-amber-500/20 disabled:opacity-50"
                >
                  <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                  Verrouiller le mode Chef (revenir en Analyste)
                </button>
              </div>
            ) : (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  if (pin.trim()) unlockMut.mutate();
                }}
                className="space-y-2"
              >
                <label htmlFor="sdat-chief-pin" className="flex items-center gap-1.5 text-xs font-semibold text-emerald-300">
                  <KeyRound className="h-3.5 w-3.5" aria-hidden="true" />
                  Déverrouiller le mode Chef de Service (Code PIN)
                </label>
                <div className="flex gap-2">
                  <input
                    id="sdat-chief-pin"
                    type="password"
                    inputMode="numeric"
                    autoComplete="off"
                    value={pin}
                    onChange={(e) => setPin(e.target.value)}
                    placeholder="Saisir le code PIN Chef..."
                    className="flex-1 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-white"
                  />
                  <button
                    type="submit"
                    disabled={!pin.trim() || unlockMut.isPending}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-emerald-500 disabled:opacity-50"
                  >
                    <Unlock className="h-3.5 w-3.5" aria-hidden="true" />
                    Activer
                  </button>
                </div>
                <p className="text-[10px] text-slate-400">
                  Le Desk reste 100 % accessible sans login pour les analystes. Le PIN protège uniquement la validation finale et les actions sensibles.
                </p>
              </form>
            )}
          </div>
        ) : (
          <div className="space-y-2">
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
            <p className="text-[10px] text-slate-500">
              Mode ouvert (dev local) : définissez <code className="text-slate-300">SDAT_CHIEF_PIN</code> dans <code className="text-slate-300">.env</code> sur la tour du service pour verrouiller le mode Chef par code PIN.
            </p>
          </div>
        )}

        <div className="pt-2 border-t border-slate-800 flex items-center justify-between gap-2">
          <span className="text-[10px] text-slate-400">Hygiène navigateur / PWA (aucune donnée sensible cachée)</span>
          <button
            type="button"
            onClick={async () => {
              try {
                if ("caches" in window) {
                  const keys = await window.caches.keys();
                  await Promise.all(keys.map((k) => window.caches.delete(k)));
                }
                if (navigator.serviceWorker?.controller) {
                  navigator.serviceWorker.controller.postMessage({ type: "CLEAR_OPENVEILLE_CACHE" });
                }
                pushToast("Cache local du navigateur vidé.", "info");
              } catch {
                pushToast("Aucun cache local à nettoyer.", "info");
              }
            }}
            className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] font-semibold text-slate-300 hover:bg-slate-800"
          >
            Vider le cache local
          </button>
        </div>
      </div>
    </ModalDialog>
  );
}
