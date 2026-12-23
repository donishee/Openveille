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
      setPin("");
    }
  }, [open, analystName]);

  useEffect(() => {
    if (whoamiQuery.data) {
      const pinReq = Boolean(whoamiQuery.data.chief_pin_required);
      const serverRole: AnalystRole = pinReq
        ? whoamiQuery.data.role === "chief"
          ? "chief"
          : "analyst"
        : "chief";
      setServerActorState(serverRole, pinReq);
    }
  }, [whoamiQuery.data, setServerActorState]);

  const pinProtected = whoamiQuery.data?.chief_pin_required ?? chiefPinRequired;

  const unlockMut = useMutation({
    mutationFn: () => api.unlockChiefMode(pin.trim(), name.trim() || undefined),
    onSuccess: (res) => {
      setAnalystProfile(name);
      setServerActorState("chief", true);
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
      qc.invalidateQueries({ queryKey: ["whoami"] });
      pushToast("Mode Chef verrouillé — retour au profil Analyste.", "info");
    },
    onError: (err: Error) => {
      pushToast(err.message || "Erreur lors du verrouillage.", "error");
    },
  });

  const handleSave = () => {
    const clean = name.trim() || "Admin SDAT";
    if (pinProtected) {
      setAnalystProfile(clean);
      pushToast(
        `Opérateur enregistré : ${clean} (${analystRole === "chief" ? "Chef de Service" : "Analyste"}).`,
        "success"
      );
    } else {
      setAnalystProfile(clean, "chief");
      pushToast(`Profil Administrateur enregistré : ${clean}.`, "success");
    }
    onClose();
  };

  return (
    <ModalDialog
      open={open}
      onClose={onClose}
      title="Profil Administrateur SDAT"
      subtitle="Identifie vos actions, cotations OTAN et validations dans le Journal d'Audit."
      maxWidthClass="w-full max-w-md"
      footer={
        <>
          <button
            type="button"
            onClick={onClose}
            className="rounded-[4px] border border-[#383e47] px-3 py-1.5 text-xs font-medium text-[#abb3bf] hover:bg-[#252a31]"
          >
            Fermer
          </button>
          <button
            type="button"
            onClick={handleSave}
            className="rounded-[4px] bg-[#2d72d2] px-4 py-1.5 text-xs font-medium text-white hover:bg-[#4c90f0]"
          >
            Enregistrer
          </button>
        </>
      }
    >
      <div className="space-y-4">
        <div className="space-y-1">
          <label htmlFor="sdat-analyst-name" className="text-xs font-medium text-[#dce0e5]">
            Nom ou initiales de l&apos;opérateur
          </label>
          <input
            id="sdat-analyst-name"
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Ex: Admin SDAT / Insp. Hassan"
            className="w-full rounded-[4px] border border-[#383e47] bg-[#111418] px-3 py-2 text-xs text-[#f6f7f9] focus:border-[#4c90f0]"
          />
        </div>

        {pinProtected ? (
          <div className="space-y-3 rounded-[4px] border border-[#2f343c] bg-[#111418] p-3.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-medium text-[#dce0e5]">Statut vérifié par le serveur</span>
              {analystRole === "chief" ? (
                <span className="inline-flex items-center gap-1 rounded-[3px] border border-[#238551]/60 bg-[#14291f] px-2 py-0.5 text-[11px] font-medium text-[#72ca9b]">
                  <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                  Chef de Service (actif)
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-[3px] border border-[#2d72d2]/60 bg-[#18283e] px-2 py-0.5 text-[11px] font-medium text-[#8abbff]">
                  <UserCheck className="h-3.5 w-3.5" aria-hidden="true" />
                  Analyste SDAT
                </span>
              )}
            </div>

            {analystRole === "chief" ? (
              <div className="space-y-2">
                <p className="text-[11px] text-[#8f99a8]">
                  Vous disposez de tous les privilèges de validation Revue SDAT et d&apos;administration.
                </p>
                <button
                  type="button"
                  onClick={() => lockMut.mutate()}
                  disabled={lockMut.isPending}
                  className="inline-flex w-full items-center justify-center gap-1.5 rounded-[4px] border border-[#c87619]/60 bg-[#2e2011] px-3 py-2 text-xs font-medium text-[#fbb360] hover:bg-[#3e2b15] disabled:opacity-50"
                >
                  <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                  Verrouiller le mode Chef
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
                <label htmlFor="sdat-chief-pin" className="flex items-center gap-1.5 text-xs font-medium text-[#72ca9b]">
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
                    className="flex-1 rounded-[4px] border border-[#383e47] bg-[#1c2127] px-3 py-1.5 text-xs text-white"
                  />
                  <button
                    type="submit"
                    disabled={!pin.trim() || unlockMut.isPending}
                    className="inline-flex items-center gap-1.5 rounded-[4px] bg-[#238551] px-3 py-1.5 text-xs font-medium text-white hover:bg-[#32a467] disabled:opacity-50"
                  >
                    <Unlock className="h-3.5 w-3.5" aria-hidden="true" />
                    Activer
                  </button>
                </div>
              </form>
            )}
          </div>
        ) : (
          <div className="rounded-[4px] border border-[#238551]/50 bg-[#14291f]/70 p-3.5 space-y-1.5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-[#43bf7b] shrink-0" aria-hidden="true" />
                <span className="text-xs font-semibold text-[#dce0e5]">Mode Administrateur · Accès complet</span>
              </div>
              <span className="rounded-[3px] border border-[#238551]/60 bg-[#14291f] px-1.5 py-0.5 text-[10px] font-medium text-[#72ca9b]">
                Actif
              </span>
            </div>
            <p className="text-[11px] leading-relaxed text-[#abb3bf]">
              Toutes les commandes sont débloquées sans restriction : validation et clôture de la Revue SDAT,
              parc Cyber/OPSEC, flux audio, dossiers d&apos;enquête et archives. La séparation des rôles pourra
              être activée ultérieurement en définissant <code className="text-[#dce0e5]">SDAT_CHIEF_PIN</code> dans <code className="text-[#dce0e5]">.env</code>.
            </p>
          </div>
        )}

        <div className="pt-2 border-t border-[#252a31] flex items-center justify-between gap-2">
          <span className="text-[11px] text-[#738091]">Hygiène navigateur / PWA (aucune donnée sensible cachée)</span>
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
            className="rounded-[4px] border border-[#383e47] bg-[#252a31] px-2.5 py-1 text-[11px] font-medium text-[#dce0e5] hover:bg-[#2f343c]"
          >
            Vider le cache local
          </button>
        </div>
      </div>
    </ModalDialog>
  );
}
