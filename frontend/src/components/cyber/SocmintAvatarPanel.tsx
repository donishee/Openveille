import { useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  ExternalLink,
  Eye,
  Fingerprint,
  FolderOpen,
  FolderPlus,
  Loader2,
  Printer,
  Radio,
  ScanFace,
  ScanSearch,
  Search,
  ShieldCheck,
  Sparkles,
  Trash2,
  Unlink,
  Upload,
  UserCheck,
  UserSearch,
  X,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import { useSocmintStore, type SocmintTab } from "../../stores/useSocmintStore";
import type { SocmintVerifyResponse } from "../../types/api";
import { formatRelativeTime, getCleanArticleUrl } from "../../utils/safe";
import {
  ChronobiologySubpanel,
  SocmintNetworksAndCibSubpanel,
  StylometrySubpanel,
} from "./SocmintForensicsSubpanels";
import { FacebookPagesSubpanel } from "./FacebookPagesSubpanel";

export function SocmintAvatarPanel({
  onSwitchToVerifyTab,
}: {
  onSwitchToVerifyTab?: () => void;
}) {
  const pushToast = useDeskStore((s) => s.pushToast);
  const qc = useQueryClient();

  // État persistant dans Zustand (zéro perte lors des pivots ou changements d'onglets)
  const subTab = useSocmintStore((s) => s.subTab);
  const setSubTab = useSocmintStore((s) => s.setSubTab);
  const handleInput = useSocmintStore((s) => s.handleInput);
  const includeMutations = useSocmintStore((s) => s.includeMutations);
  const huntRes = useSocmintStore((s) => s.huntRes);
  const avatarUrlInput = useSocmintStore((s) => s.avatarUrlInput);
  const avatarLabel = useSocmintStore((s) => s.avatarLabel);
  const avatarRes = useSocmintStore((s) => s.avatarRes);
  const patchSocmint = useSocmintStore((s) => s.patch);
  const applyStyloPrefill = useSocmintStore((s) => s.applyStyloPrefill);
  const applyThreadPrefill = useSocmintStore((s) => s.applyThreadPrefill);
  const loadInvestigationDetail = useSocmintStore((s) => s.loadInvestigationDetail);

  // Contrôle local léger : confirmation suppression, rattachement isolé par carte, vérification SHA-256, annulation scan
  const [attachTargetId, setAttachTargetId] = useState<number | null>(null);
  const [selectedCaseByInv, setSelectedCaseByInv] = useState<Record<number, string>>({});
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [verifyByInv, setVerifyByInv] = useState<Record<number, SocmintVerifyResponse>>({});
  const [brokenImages, setBrokenImages] = useState<Record<string, boolean>>({});
  const huntAbortRef = useRef<AbortController | null>(null);

  const historyQuery = useQuery({
    queryKey: ["socmint-history"],
    queryFn: () => api.getSocmintHistory(40),
  });

  const casesQuery = useQuery({
    queryKey: ["cases-list-socmint"],
    queryFn: () => api.getCases(),
    staleTime: 30_000,
  });

  const refreshHistory = () => {
    qc.invalidateQueries({ queryKey: ["socmint-history"] });
  };

  const huntMut = useMutation({
    mutationFn: (overrideHandle?: string) => {
      huntAbortRef.current?.abort();
      const ctrl = new AbortController();
      huntAbortRef.current = ctrl;
      return api.runSocmintUsernameHunt(
        {
          username: (overrideHandle ?? handleInput).trim(),
          include_mutations: includeMutations,
          save_investigation: true,
        },
        ctrl.signal
      );
    },
    onSuccess: (res) => {
      huntAbortRef.current = null;
      patchSocmint({ huntRes: res, handleInput: res.email_input || res.username });
      refreshHistory();
      pushToast(
        res.network_degraded
          ? `Scan '@${res.username}' dégradé (blocages WAF/réseau) — ${res.hits_count} profil(s).`
          : `Chasse '@${res.username}' : ${res.hits_count} profil(s) trouvé(s) sur ${res.platforms_checked} testés.`,
        res.hits_count > 0 ? "success" : "warning"
      );
    },
    onError: (e: Error) => {
      huntAbortRef.current = null;
      pushToast(e.message, "error");
    },
  });

  const avatarUrlMut = useMutation({
    mutationFn: ({ url, label }: { url: string; label: string }) =>
      api.analyzeSocmintAvatarUrl(url.trim(), label.trim() || "Avatar suspect"),
    onSuccess: (res) => {
      patchSocmint({ avatarRes: res, subTab: "avatar" });
      refreshHistory();
      pushToast(res.verdict, res.overall_risk >= 55 ? "warning" : "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const avatarVaultMut = useMutation({
    mutationFn: ({ sha256, label }: { sha256: string; label: string }) =>
      api.analyzeSocmintFacebookVaultAvatar(sha256, label.trim() || "Avatar Facebook sanctuarisé"),
    onSuccess: (res) => {
      patchSocmint({ avatarRes: res, subTab: "avatar" });
      refreshHistory();
      pushToast(`Autopsie locale (coffre SHA-256) : ${res.verdict}`, res.overall_risk >= 55 ? "warning" : "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const avatarFileMut = useMutation({
    mutationFn: (file: File) => {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("target_handle", avatarLabel.trim() || file.name);
      return api.analyzeSocmintAvatarFile(fd);
    },
    onSuccess: (res) => {
      patchSocmint({ avatarRes: res });
      refreshHistory();
      pushToast(res.verdict, res.overall_risk >= 55 ? "warning" : "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const sendAvatarToVerifyMut = useMutation({
    mutationFn: (imgUrl: string) => api.verifyMediaUrl(imgUrl, true),
    onSuccess: (vRes) => {
      qc.invalidateQueries({ queryKey: ["verify-history"] });
      pushToast(
        vRes.earliest_date_found
          ? `Avatar vérifié sur TinEye/Yandex — 1ère trace : ${vRes.earliest_date_found}`
          : "Avatar envoyé dans Vérif Image (TinEye + Yandex + Google Lens).",
        vRes.verdict_level === "recycled_old" ? "warning" : "success"
      );
      onSwitchToVerifyTab?.();
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const loadDetailMut = useMutation({
    mutationFn: (invId: number) => api.getSocmintDetail(invId),
    onSuccess: (detail) => {
      loadInvestigationDetail(detail);
      pushToast(`Enquête ${detail.case_code} rechargée dans l'atelier.`, "info");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const verifyMut = useMutation({
    mutationFn: (invId: number) => api.verifySocmintInvestigation(invId),
    onSuccess: (verif) => {
      setVerifyByInv((prev) => ({ ...prev, [verif.investigation_id]: verif }));
      pushToast(verif.reason, verif.valid ? "success" : "error");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const attachCaseMut = useMutation({
    mutationFn: ({ invId, caseId }: { invId: number; caseId: number }) =>
      api.attachSocmintToCase(invId, caseId, "Enquête SOCMINT / Anti-Avatar rattachée"),
    onSuccess: () => {
      setAttachTargetId(null);
      refreshHistory();
      qc.invalidateQueries({ queryKey: ["cases"] });
      qc.invalidateQueries({ queryKey: ["case-detail"] });
      pushToast("Enquête SOCMINT scellée et rattachée au Dossier SDAT.", "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const detachCaseMut = useMutation({
    mutationFn: (invId: number) => api.detachSocmintFromCase(invId),
    onSuccess: () => {
      refreshHistory();
      qc.invalidateQueries({ queryKey: ["cases"] });
      qc.invalidateQueries({ queryKey: ["case-detail"] });
      pushToast("Enquête détachée du dossier.", "info");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const deleteMut = useMutation({
    mutationFn: (id: number) => api.deleteSocmintInvestigation(id),
    onSuccess: () => {
      setConfirmDeleteId(null);
      refreshHistory();
      pushToast("Enquête SOCMINT supprimée.", "info");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const pivotUsername = (handle: string) => {
    const clean = handle.trim().replace(/^@/, "");
    patchSocmint({ handleInput: clean, subTab: "username" });
    huntMut.mutate(clean);
  };

  const pivotAvatar = (url: string, label: string) => {
    patchSocmint({ avatarUrlInput: url, avatarLabel: label, subTab: "avatar" });
    avatarUrlMut.mutate({ url, label });
  };

  const riskBadge = (score: number) => {
    if (score >= 70) return "bg-rose-600/25 border-rose-500/50 text-rose-200";
    if (score >= 45) return "bg-amber-600/25 border-amber-500/50 text-amber-200";
    return "bg-emerald-600/25 border-emerald-500/50 text-emerald-200";
  };

  return (
    <div className="space-y-5">
      {/* En-tête Centre SOCMINT & Anti-Avatar */}
      <div className="rounded-xl border border-violet-500/35 bg-slate-900/85 p-4 space-y-3">
        <div>
          <h2 className="text-sm font-extrabold text-white flex items-center gap-2">
            <UserSearch className="h-4 w-4 text-violet-400" aria-hidden="true" />
            Centre SOCMINT &amp; Démasquage de Comptes Avatars V9.3 (0 Clé API · 100 % CPU)
          </h2>
          <p className="text-[11px] text-slate-400 mt-0.5">
            Démasquez les <strong>faux comptes, trolls et réseaux coordonnés</strong> en croisant 5 preuves :{" "}
            <strong>Chasseur 62 plateformes</strong> (Maigret/WhatsMyName via <code>safe_fetch</code>),{" "}
            <strong>Autopsie Avatar YuNet ONNX + FFT Hann + SRM + C2PA</strong>,{" "}
            <strong>SOCMINT Telegram paginé / Fils AR-SO-AM / CIB</strong>,{" "}
            <strong>Stylométrie Würzburg Cosine Delta + Impostors</strong> et{" "}
            <strong>Chronobiologie 24h × 7j + Monte-Carlo</strong>.
          </p>
        </div>

        {/* 6 ateliers SOCMINT & Anti-Avatar */}
        <div className="flex flex-wrap gap-1.5">
          {[
            { id: "username", label: "1. Chasseur Pseudos (62 sites)", icon: UserSearch },
            { id: "avatar", label: "2. Autopsie Avatar (YuNet / IA)", icon: ScanFace },
            { id: "socmint_net", label: "3. SOCMINT Telegram, Fils & CIB", icon: Radio },
            { id: "stylometry", label: "4. Stylométrie (Cosine Delta)", icon: Fingerprint },
            { id: "chrono", label: "5. Chronobiologie & Fuseau Réel", icon: Clock },
            { id: "facebook", label: "6. Pages Facebook Publiques", icon: Radio },
          ].map((t) => {
            const Icon = t.icon;
            const active = subTab === t.id;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => setSubTab(t.id as SocmintTab)}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold transition-colors ${
                  active
                    ? "bg-violet-600 text-white"
                    : "border border-slate-700 bg-slate-950 text-slate-300 hover:bg-slate-800"
                }`}
              >
                <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t.label}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Corps principal : Atelier actif (3 cols) + Historique SOCMINT (1 col) */}
      <div className="grid grid-cols-1 lg:grid-cols-4 gap-5">
        <div className="lg:col-span-3 space-y-4">
          {/* ATELIER 1 : CHASSEUR DE PSEUDOS 62 PLATEFORMES */}
          {subTab === "username" && (
            <div className="space-y-4">
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  if (handleInput.trim() && !huntMut.isPending) huntMut.mutate(undefined);
                }}
                className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3"
              >
                <div className="flex flex-wrap gap-2">
                  <input
                    type="text"
                    value={handleInput}
                    onChange={(e) => patchSocmint({ handleInput: e.target.value })}
                    placeholder="Pseudo, URL sociale ou e-mail Gravatar (ex: ahmed_djib99 ou nom@domaine.com)..."
                    className="flex-1 min-w-[220px] rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white placeholder:text-slate-500"
                    required
                  />
                  <button
                    type="submit"
                    disabled={huntMut.isPending || !handleInput.trim()}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 px-4 py-2 text-xs font-bold text-white hover:bg-violet-500 disabled:opacity-50"
                  >
                    {huntMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Search className="h-3.5 w-3.5" />}
                    <span>{huntMut.isPending ? "Scan 62 plateformes..." : "Lancer la chasse"}</span>
                  </button>
                  {huntMut.isPending && (
                    <button
                      type="button"
                      onClick={() => huntAbortRef.current?.abort()}
                      className="inline-flex items-center gap-1 rounded-lg border border-rose-500/50 bg-rose-950/60 px-3 py-2 text-xs font-bold text-rose-200 hover:bg-rose-900/60"
                    >
                      <X className="h-3.5 w-3.5" /> Annuler
                    </button>
                  )}
                </div>
                <label className="inline-flex items-center gap-2 text-[11px] text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={includeMutations}
                    onChange={(e) => patchSocmint({ includeMutations: e.target.checked })}
                    className="rounded border-slate-600 bg-slate-900 accent-violet-500"
                  />
                  <span>
                    Inclure les <strong>mutations automatiques</strong> (<code>_</code>, <code>-</code>, <code>.</code>, <code>253</code>, <code>dj</code>, <code>real_</code>, <code>off_</code>) sur les plateformes fiables
                  </span>
                </label>
              </form>

              {huntRes && (
                <div className="space-y-4">
                  {huntRes.blocked_by_sovereign_mode ? (
                    <div className="rounded-xl border border-amber-500/40 bg-amber-950/30 p-4 text-xs text-amber-200">
                      Chasse externe suspendue car le <strong>Mode Souverain Strict</strong> est activé.
                    </div>
                  ) : (
                    <>
                      {/* Télémétrie honnête WAF / Rate-limit */}
                      {huntRes.telemetry && (
                        <div
                          className={`rounded-xl border p-2.5 text-[11px] flex flex-wrap items-center gap-3 ${
                            huntRes.network_degraded
                              ? "border-amber-500/50 bg-amber-950/30 text-amber-200"
                              : "border-slate-800 bg-slate-950/70 text-slate-300"
                          }`}
                        >
                          <span className="font-bold text-white">Télémétrie :</span>
                          <span className="text-emerald-300">Trouvés : <strong>{huntRes.telemetry.found}</strong></span>
                          <span>Absents : <strong>{huntRes.telemetry.not_found}</strong></span>
                          <span className={huntRes.telemetry.waf_blocked > 0 ? "text-amber-300" : ""}>
                            WAF 403 : <strong>{huntRes.telemetry.waf_blocked}</strong>
                          </span>
                          <span className={huntRes.telemetry.rate_limited > 0 ? "text-rose-300" : ""}>
                            Rate-limit 429 : <strong>{huntRes.telemetry.rate_limited}</strong>
                          </span>
                          <span>Erreurs réseau : <strong>{huntRes.telemetry.network_errors}</strong></span>
                          {huntRes.telemetry.skipped > 0 && (
                            <span className="text-slate-400">Ignorés (DNS) : <strong>{huntRes.telemetry.skipped}</strong></span>
                          )}
                        </div>
                      )}

                      {/* Pivots récursifs découverts dans les bios + Galerie d'avatars */}
                      {(huntRes.discovered_pivots.secondary_handles.length > 0 ||
                        huntRes.discovered_pivots.emails.length > 0 ||
                        huntRes.discovered_pivots.avatars.length > 0 ||
                        huntRes.mutations_suggested.length > 0) && (
                        <div className="rounded-xl border border-cyan-500/30 bg-slate-900/80 p-3.5 space-y-2.5 text-[11px]">
                          <div className="font-extrabold text-cyan-300 uppercase">Pivots Récursifs, Avatars &amp; Variantes</div>
                          {huntRes.discovered_pivots.secondary_handles.length > 0 && (
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="text-slate-400">Pseudos liés détectés :</span>
                              {huntRes.discovered_pivots.secondary_handles.map((sh) => (
                                <button
                                  key={sh}
                                  type="button"
                                  onClick={() => pivotUsername(sh)}
                                  className="rounded bg-rose-600/25 border border-rose-500/50 px-2 py-0.5 font-mono text-[10.5px] font-bold text-rose-200 hover:bg-rose-600/40"
                                >
                                  Pivot @{sh}
                                </button>
                              ))}
                            </div>
                          )}
                          {huntRes.discovered_pivots.emails.length > 0 && (
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="text-slate-400">Emails exposés :</span>
                              {huntRes.discovered_pivots.emails.map((em) => (
                                <button
                                  key={em}
                                  type="button"
                                  onClick={() => pivotUsername(em)}
                                  className="rounded bg-emerald-950/60 border border-emerald-500/40 px-2 py-0.5 font-mono text-emerald-200 hover:bg-emerald-900/60"
                                  title="Tester cet e-mail (Gravatar SHA-256 + partie locale)"
                                >
                                  {em}
                                </button>
                              ))}
                            </div>
                          )}
                          {huntRes.discovered_pivots.avatars.length > 0 && (
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="text-slate-400">Avatars découverts ({huntRes.discovered_pivots.avatars.length}) :</span>
                              {huntRes.discovered_pivots.avatars.map((av, idx) => (
                                <button
                                  key={`${av.platform}-${idx}`}
                                  type="button"
                                  onClick={() => pivotAvatar(av.url, `${av.platform}:${av.display_name}`)}
                                  className="inline-flex items-center gap-1.5 rounded-full border border-amber-500/40 bg-slate-950 pr-2.5 pl-1 py-0.5 text-[10px] text-amber-200 hover:border-amber-400"
                                  title="Lancer l'autopsie YuNet / FFT / pHash sur cet avatar"
                                >
                                  {!brokenImages[av.url] && (
                                    <img
                                      src={`/api/media/proxy?url=${encodeURIComponent(av.url)}`}
                                      alt={av.platform}
                                      onError={() => setBrokenImages((p) => ({ ...p, [av.url]: true }))}
                                      className="h-5 w-5 rounded-full object-cover"
                                    />
                                  )}
                                  <span>{av.platform}</span>
                                </button>
                              ))}
                            </div>
                          )}
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="text-slate-400">Tester une variante :</span>
                            {huntRes.mutations_suggested.map((m) => (
                              <button
                                key={m}
                                type="button"
                                onClick={() => pivotUsername(m)}
                                className="rounded border border-slate-700 bg-slate-950 px-2 py-0.5 font-mono text-[10px] text-slate-300 hover:border-violet-400 hover:text-white"
                              >
                                {m}
                              </button>
                            ))}
                          </div>
                        </div>
                      )}

                      {/* Grille des profils confirmés */}
                      <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3">
                        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                          <strong className="text-white">
                            {huntRes.hits_count} profil(s) confirmé(s) sur {huntRes.platforms_checked} testés pour{" "}
                            <span className="text-violet-300">@{huntRes.username}</span>
                          </strong>
                          {huntRes.investigation && (
                            <div className="flex items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() => verifyMut.mutate(huntRes.investigation!.id)}
                                className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-950/40 px-2.5 py-1 text-[11px] font-bold text-emerald-200 hover:bg-emerald-900/50"
                              >
                                <ShieldCheck className="h-3 w-3" /> Vérifier SHA-256
                              </button>
                              <a
                                href={`/api/socmint/${huntRes.investigation.id}/report`}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-slate-800"
                              >
                                <Printer className="h-3 w-3" /> Rapport A4
                              </a>
                            </div>
                          )}
                        </div>

                        {huntRes.hits.length === 0 ? (
                          <p className="text-xs text-slate-400">
                            {huntRes.network_degraded
                              ? "Majorité des sondes bloquées par WAF / rate-limit ou erreur réseau : vérifiez la connectivité ou réessayez."
                              : "Aucun profil public trouvé sous ce pseudo exact : c'est souvent le signe d'un compte jetable/avatar isolé. Essayez les variantes ci-dessus ou basculez sur l'Autopsie Avatar et la Stylométrie."}
                          </p>
                        ) : (
                          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                            {huntRes.hits.map((h, i) => {
                              const cleanHref = getCleanArticleUrl(h.url);
                              return (
                                <div key={i} className="rounded-xl border border-slate-800 bg-slate-950/85 p-3 space-y-2 flex flex-col justify-between">
                                  <div className="flex items-start gap-2.5">
                                    {h.avatar_url && !brokenImages[h.avatar_url] ? (
                                      <img
                                        src={`/api/media/proxy?url=${encodeURIComponent(h.avatar_url)}`}
                                        alt={h.display_name}
                                        onError={() => setBrokenImages((p) => ({ ...p, [h.avatar_url]: true }))}
                                        className="h-11 w-11 rounded-full object-cover border border-slate-700 shrink-0 bg-slate-900"
                                      />
                                    ) : (
                                      <div className="h-11 w-11 rounded-full bg-slate-900 border border-slate-800 flex items-center justify-center text-slate-500 shrink-0">
                                        <UserCheck className="h-4 w-4" />
                                      </div>
                                    )}
                                    <div className="min-w-0 flex-1">
                                      <div className="flex items-center gap-1.5 flex-wrap">
                                        <span className="rounded bg-violet-600/30 px-1.5 py-0.5 text-[10px] font-bold text-violet-200">{h.platform}</span>
                                        {h.is_mutation && (
                                          <span className="rounded bg-amber-600/30 px-1.5 py-0.5 text-[9.5px] font-bold text-amber-200">Mutation</span>
                                        )}
                                        <span className="text-[10px] text-slate-500">{h.verified_method}</span>
                                      </div>
                                      <div className="text-xs font-bold text-white truncate mt-0.5">{h.display_name || h.username}</div>
                                      {h.bio && <p className="text-[10.5px] text-slate-400 line-clamp-2 mt-0.5">{h.bio}</p>}
                                      {/* Preuves secondaires extraites sur la fiche */}
                                      {(h.emails.length > 0 || h.secondary_handles.length > 0 || h.links.length > 0) && (
                                        <div className="flex flex-wrap gap-1 mt-1.5">
                                          {h.emails.map((em) => (
                                            <span key={em} className="rounded bg-emerald-950/60 border border-emerald-500/30 px-1.5 py-0.2 font-mono text-[9.5px] text-emerald-200">
                                              {em}
                                            </span>
                                          ))}
                                          {h.secondary_handles.map((sh) => (
                                            <button
                                              key={sh}
                                              type="button"
                                              onClick={() => pivotUsername(sh)}
                                              className="rounded bg-cyan-950/60 border border-cyan-500/30 px-1.5 py-0.2 font-mono text-[9.5px] text-cyan-200 hover:bg-cyan-900"
                                            >
                                              @{sh}
                                            </button>
                                          ))}
                                          {h.links.slice(0, 2).map((lk, li) => {
                                            const safeLk = getCleanArticleUrl(lk);
                                            return safeLk !== "#" ? (
                                              <a
                                                key={li}
                                                href={safeLk}
                                                target="_blank"
                                                rel="noopener noreferrer"
                                                className="rounded bg-slate-800 px-1.5 py-0.2 text-[9.5px] text-sky-300 truncate max-w-[160px] hover:underline"
                                              >
                                                {lk}
                                              </a>
                                            ) : null;
                                          })}
                                        </div>
                                      )}
                                    </div>
                                  </div>

                                  <div className="flex flex-wrap items-center gap-1.5 pt-1 border-t border-slate-800/80">
                                    {cleanHref !== "#" && (
                                      <a
                                        href={cleanHref}
                                        target="_blank"
                                        rel="noopener noreferrer"
                                        className="inline-flex items-center gap-1 rounded bg-slate-800 px-2 py-1 text-[10.5px] font-semibold text-slate-200 hover:bg-slate-700"
                                      >
                                        Ouvrir profil <ExternalLink className="h-3 w-3" />
                                      </a>
                                    )}
                                    {h.avatar_url && (
                                      <>
                                        <button
                                          type="button"
                                          onClick={() => pivotAvatar(h.avatar_url, `${h.platform}:@${h.username}`)}
                                          className="inline-flex items-center gap-1 rounded bg-amber-600/85 px-2 py-1 text-[10.5px] font-bold text-white hover:bg-amber-500"
                                        >
                                          <ScanFace className="h-3 w-3" /> Autopsie Avatar
                                        </button>
                                        <button
                                          type="button"
                                          disabled={sendAvatarToVerifyMut.isPending}
                                          onClick={() => sendAvatarToVerifyMut.mutate(h.avatar_url)}
                                          className="inline-flex items-center gap-1 rounded bg-cyan-600/85 px-2 py-1 text-[10.5px] font-bold text-white hover:bg-cyan-500"
                                        >
                                          <ScanSearch className="h-3 w-3" /> Inversée
                                        </button>
                                      </>
                                    )}
                                  </div>
                                </div>
                              );
                            })}
                          </div>
                        )}
                      </div>
                    </>
                  )}
                </div>
              )}
            </div>
          )}

          {/* ATELIER 2 : AUTOPSIE FORENSIQUE D'AVATAR (YUNET ONNX + FFT HANN + SRM + C2PA + MIH pHash) */}
          {subTab === "avatar" && (
            <div className="space-y-4">
              <div className="rounded-xl border border-amber-500/35 bg-slate-900/80 p-4 space-y-3">
                <div>
                  <h3 className="text-xs font-extrabold uppercase tracking-wider text-amber-300 flex items-center gap-1.5">
                    <ScanFace className="h-4 w-4" />
                    Autopsie Forensique d&apos;Avatar V9.3 (YuNet ONNX + FFT 2D Hann + Résidu SRM + C2PA + pHash O(1))
                  </h3>
                  <p className="text-[11px] text-slate-400">
                    Détection faciale biométrique <strong>YuNet ONNX CPU</strong> (repères oculaires verts vs gabarit FFHQ rose), analyse spectrale <strong>FFT 2D native</strong>, carte de bruit <strong>SRM 3×3</strong>, sémantique <strong>C2PA/IPTC/PNG zTXt</strong> (capture authentique vs IA) et clustering <strong>Multi-Index Hashing O(1)</strong>.
                  </p>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      if (avatarUrlInput.trim()) avatarUrlMut.mutate({ url: avatarUrlInput, label: avatarLabel });
                    }}
                    className="md:col-span-2 rounded-lg border border-slate-800 bg-slate-950/80 p-3 space-y-2"
                  >
                    <input
                      type="text"
                      value={avatarLabel}
                      onChange={(e) => patchSocmint({ avatarLabel: e.target.value })}
                      placeholder="Nom / @pseudo du compte suspect (ex: fb:Jean_Djib)..."
                      className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-white"
                    />
                    <div className="flex gap-2">
                      <input
                        type="url"
                        value={avatarUrlInput}
                        onChange={(e) => patchSocmint({ avatarUrlInput: e.target.value })}
                        placeholder="https://.../photo-profil.jpg"
                        className="flex-1 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-white"
                        required
                      />
                      <button
                        type="submit"
                        disabled={avatarUrlMut.isPending}
                        className="inline-flex items-center gap-1 rounded-lg bg-amber-600 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-amber-500 disabled:opacity-50"
                      >
                        {avatarUrlMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
                        Analyser URL
                      </button>
                    </div>
                  </form>

                  <label className="rounded-lg border-2 border-dashed border-slate-700 bg-slate-950/75 p-3 flex flex-col items-center justify-center text-center cursor-pointer hover:border-amber-500/60">
                    {avatarFileMut.isPending ? (
                      <Loader2 className="h-5 w-5 text-amber-400 animate-spin mb-1" />
                    ) : (
                      <Upload className="h-5 w-5 text-amber-400 mb-1" />
                    )}
                    <span className="text-xs font-bold text-white">Déposer photo de profil</span>
                    <span className="text-[10px] text-slate-400">JPG / PNG / WebP (max 15 Mo)</span>
                    <input
                      type="file"
                      accept="image/*"
                      className="hidden"
                      onChange={(e) => {
                        const f = e.target.files?.[0];
                        if (f) avatarFileMut.mutate(f);
                        e.target.value = "";
                      }}
                    />
                  </label>
                </div>
              </div>

              {avatarRes && avatarRes.investigation && (
                <div className="rounded-xl border border-slate-800 bg-slate-900/85 p-4 space-y-4">
                  <div
                    className={`rounded-lg border p-3 text-xs font-extrabold flex flex-wrap items-center justify-between gap-2 ${
                      avatarRes.overall_risk >= 60
                        ? "border-rose-500/60 bg-rose-950/45 text-rose-100"
                        : avatarRes.overall_risk >= 30
                          ? "border-amber-500/50 bg-amber-950/35 text-amber-100"
                          : "border-emerald-500/40 bg-emerald-950/30 text-emerald-100"
                    }`}
                  >
                    <span className="flex items-center gap-2">
                      {avatarRes.overall_risk >= 30 ? <AlertTriangle className="h-4 w-4 shrink-0" /> : <CheckCircle2 className="h-4 w-4 shrink-0" />}
                      {avatarRes.verdict}
                    </span>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <a
                        href={`/api/socmint/${avatarRes.investigation.id}/report`}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 rounded-lg bg-slate-900/90 border border-slate-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-slate-800"
                      >
                        <Printer className="h-3 w-3" /> Rapport A4
                      </a>
                      {avatarRes.avatar_url && (
                        <button
                          type="button"
                          disabled={sendAvatarToVerifyMut.isPending}
                          onClick={() => sendAvatarToVerifyMut.mutate(avatarRes.avatar_url)}
                          className="inline-flex items-center gap-1 rounded-lg bg-cyan-600 px-3 py-1 text-[11px] font-bold text-white hover:bg-cyan-500"
                        >
                          <ScanSearch className="h-3.5 w-3.5" /> Photo volée (TinEye/Yandex)
                        </button>
                      )}
                    </div>
                  </div>

                  {/* Planche visuelle forensique : Original + Grille YuNet/Bellingcat + Résidu SRM */}
                  <div className={`grid grid-cols-1 ${avatarRes.noise_asset ? "md:grid-cols-3" : "md:grid-cols-2"} gap-3`}>
                    <div className="rounded-lg border border-slate-800 bg-black p-2.5 space-y-1.5">
                      <div className="text-[11px] font-bold text-slate-300">
                        Original ({avatarRes.geometry.width}×{avatarRes.geometry.height})
                      </div>
                      <img
                        src={`/api/socmint/${avatarRes.investigation.id}/asset/${avatarRes.avatar_asset}`}
                        alt="Avatar original"
                        onError={(e) => { (e.currentTarget as HTMLImageElement).style.display = "none"; }}
                        className="max-h-60 mx-auto rounded object-contain"
                      />
                    </div>
                    <div className="rounded-lg border border-rose-500/35 bg-black p-2.5 space-y-1.5">
                      <div className="text-[11px] font-bold text-rose-300 flex items-center gap-1">
                        <Eye className="h-3.5 w-3.5" /> Grille Bellingcat + YuNet ONNX
                      </div>
                      <img
                        src={`/api/socmint/${avatarRes.investigation.id}/asset/${avatarRes.grid_asset}`}
                        alt="Grille StyleGAN YuNet"
                        onError={(e) => { (e.currentTarget as HTMLImageElement).style.display = "none"; }}
                        className="max-h-60 mx-auto rounded object-contain"
                      />
                      <p className="text-[10px] text-slate-400">
                        Vert = vrais repères YuNet · Rose = cibles FFHQ StyleGAN (37%/63%, 47%).
                      </p>
                    </div>
                    {avatarRes.noise_asset && (
                      <div className="rounded-lg border border-cyan-500/35 bg-black p-2.5 space-y-1.5">
                        <div className="text-[11px] font-bold text-cyan-300">Carte Résidu Bruit Capteur (SRM)</div>
                        <img
                          src={`/api/socmint/${avatarRes.investigation.id}/asset/${avatarRes.noise_asset}`}
                          alt="Résidu bruit capteur"
                          onError={(e) => { (e.currentTarget as HTMLImageElement).style.display = "none"; }}
                          className="max-h-60 mx-auto rounded object-contain"
                        />
                        <p className="text-[10px] text-slate-400">
                          SRM σ = {avatarRes.dqt_fft.srm_noise_std ?? "N/A"} · Corr. RGB = {avatarRes.dqt_fft.srm_rgb_corr ?? "N/A"}
                        </p>
                      </div>
                    )}
                  </div>

                  {/* Fiche technique probante complète (SHA-256, YuNet, C2PA, EXIF, DQT/FFT, Hashes) */}
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-[11px]">
                    <div className="rounded-lg border border-slate-800 bg-slate-950/85 p-3 space-y-1">
                      <div className="font-extrabold text-cyan-300 uppercase text-[10px]">Empreinte &amp; Biométrie YuNet</div>
                      <div className="font-mono text-[10px] text-slate-300 break-all">
                        SHA-256 original : <strong className="text-sky-300">{avatarRes.sha256}</strong>
                      </div>
                      <div className="text-slate-300">
                        Visage YuNet : <strong>{avatarRes.geometry.face_detected ? `Détecté (${Math.round((avatarRes.geometry.face_confidence || 0) * 100)}%)` : "Non détecté"}</strong>
                        {avatarRes.geometry.stylegan_eye_alignment_err != null && (
                          <> · Écart FFHQ : <strong>{avatarRes.geometry.stylegan_eye_alignment_err}</strong></>
                        )}
                      </div>
                      <div className="text-slate-400">
                        Symétrie oculaire : <strong>{avatarRes.geometry.eye_symmetry_corr}</strong> · Contraste : {avatarRes.geometry.eye_zone_contrast}
                      </div>
                      {avatarRes.hashes && (
                        <div className="font-mono text-[9.5px] text-slate-500 pt-1">
                          dHash: {avatarRes.hashes.dhash_hex} · pHash: {avatarRes.hashes.phash_hex} · center: {avatarRes.hashes.center_dhash_hex}
                        </div>
                      )}
                    </div>

                    <div className="rounded-lg border border-slate-800 bg-slate-950/85 p-3 space-y-1">
                      <div className="font-extrabold text-amber-300 uppercase text-[10px]">C2PA / EXIF / DQT &amp; FFT 2D Native</div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span
                          className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${
                            avatarRes.c2pa.c2pa_verdict === "ai_generated" || avatarRes.c2pa.has_ai_marker
                              ? "bg-rose-600/30 text-rose-200"
                              : avatarRes.c2pa.c2pa_verdict === "authentic_capture"
                                ? "bg-emerald-600/30 text-emerald-200"
                                : "bg-slate-800 text-slate-300"
                          }`}
                        >
                          C2PA : {avatarRes.c2pa.c2pa_verdict || (avatarRes.c2pa.has_c2pa ? "présent" : "absent")}
                        </span>
                        <span className="text-slate-300">
                          EXIF : {avatarRes.exif.has_exif ? `${avatarRes.exif.exif_tag_count} tags (${avatarRes.exif.camera_make || avatarRes.exif.software || "présent"})` : "Absent"}
                        </span>
                      </div>
                      <div className="text-slate-300">
                        DQT : <strong>{avatarRes.dqt_fft.platform_signature}</strong>
                        {avatarRes.dqt_fft.estimated_quality != null && ` (Q~${avatarRes.dqt_fft.estimated_quality})`}
                      </div>
                      <div className="text-slate-400">
                        FFT HF : <strong>{avatarRes.dqt_fft.fft_hf_ratio ?? "N/A"}%</strong>
                        {avatarRes.dqt_fft.fft_periodic_peak_z != null && ` · Pic z=${avatarRes.dqt_fft.fft_periodic_peak_z}`}
                        {avatarRes.dqt_fft.fft_radial_slope != null && ` · Pente=${avatarRes.dqt_fft.fft_radial_slope}`}
                      </div>
                    </div>
                  </div>

                  {avatarRes.cluster_matches.length > 0 && (
                    <div className="rounded-lg border border-rose-500/50 bg-rose-950/35 p-3 space-y-1.5 text-xs text-rose-100">
                      <div className="font-extrabold">⚠ CLUSTERING MULTI-COMPTES (MIH pHash O(1)) : Avatar déjà vu dans la base SDAT !</div>
                      {avatarRes.cluster_matches.map((m, i) => (
                        <div key={i} className="text-[11px]">
                          • <strong>{m.ref_code}</strong> ({m.source}) — Cible : <strong>{m.target}</strong> · {m.match_kind} (distance {m.distance}/64)
                        </div>
                      ))}
                    </div>
                  )}

                  <div className="space-y-1 text-[11px] text-slate-300">
                    <div className="font-bold text-slate-200">Indices techniques relevés (Score IA : {avatarRes.ai_face_score}/100) :</div>
                    {avatarRes.signals.map((s, i) => (
                      <div key={i}>• {s}</div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* ATELIER 3 : SOCMINT TELEGRAM, LIENS SOCIAUX, FILS DE COMMENTAIRES, CIB & DORKS */}
          {subTab === "socmint_net" && (
            <SocmintNetworksAndCibSubpanel
              onSaved={refreshHistory}
              onPivotUsername={pivotUsername}
              onPivotAvatarUrl={pivotAvatar}
              onSendTextToStylometry={(txt, label) => applyStyloPrefill(txt, label)}
            />
          )}

          {/* ATELIER 4 : STYLOMÉTRIE FORENSIQUE */}
          {subTab === "stylometry" && <StylometrySubpanel onSaved={refreshHistory} />}

          {/* ATELIER 5 : CHRONOBIOLOGIE 24h × 7j & FUSEAU RÉEL */}
          {subTab === "chrono" && <ChronobiologySubpanel onSaved={refreshHistory} />}

          {/* ATELIER 6 : SUIVI DE PAGES PUBLIQUES FACEBOOK (SOCMINT CONTINU + COFFRE MÉDIAS + IDENTITY DRIFT) */}
          {subTab === "facebook" && (
            <FacebookPagesSubpanel
              onPivotUsername={pivotUsername}
              onPivotAvatarUrl={pivotAvatar}
              onPivotVaultedAvatar={(sha256, label) => {
                patchSocmint({ avatarLabel: label, subTab: "avatar" });
                avatarVaultMut.mutate({ sha256, label });
              }}
              onSendImageToVerify={(imgUrl) => sendAvatarToVerifyMut.mutate(imgUrl)}
              onSendTextToStylometry={(txt, label) => applyStyloPrefill(txt, label)}
              onSendTextToThread={(txt, plat) => applyThreadPrefill(txt, plat)}
            />
          )}
        </div>

        {/* Colonne droite : Historique Enquêtes SOCMINT, Rechargement, Vérification SHA-256 & Dossier SDAT */}
        <aside className="rounded-xl border border-slate-800 bg-slate-900/75 p-3 space-y-2.5 h-fit">
          <h3 className="text-xs font-extrabold uppercase tracking-wider text-slate-300">
            Historique SOCMINT ({historyQuery.data?.length ?? 0})
          </h3>
          {historyQuery.isLoading ? (
            <div className="flex items-center gap-2 text-[11px] text-slate-400 py-2">
              <Loader2 className="h-3.5 w-3.5 animate-spin" /> Chargement de l&apos;historique...
            </div>
          ) : historyQuery.isError ? (
            <div className="rounded-lg border border-rose-500/40 bg-rose-950/30 p-2 text-[11px] text-rose-200">
              Erreur de chargement : {(historyQuery.error as Error)?.message || "serveur inaccessible"}
            </div>
          ) : (historyQuery.data || []).length === 0 ? (
            <p className="text-[11px] text-slate-500">Aucune enquête SOCMINT enregistrée.</p>
          ) : (
            <div className="space-y-2 max-h-[720px] overflow-y-auto pr-1">
              {(historyQuery.data || []).map((inv) => {
                const verif = verifyByInv[inv.id];
                const cardSelectedCase = selectedCaseByInv[inv.id] ?? (inv.case_id ? String(inv.case_id) : "");
                return (
                  <div key={inv.id} className="rounded-lg border border-slate-800 bg-slate-950/80 p-2.5 space-y-1.5">
                    <div className="flex items-start justify-between gap-1.5">
                      <button
                        type="button"
                        onClick={() => loadDetailMut.mutate(inv.id)}
                        className="min-w-0 flex-1 text-left group"
                        title="Recharger cette enquête dans son atelier"
                      >
                        <div className="flex items-center gap-1.5 text-[10px] flex-wrap">
                          <span className="font-mono font-bold text-violet-300 group-hover:underline">{inv.case_code}</span>
                          <span className={`rounded border px-1 py-0.2 font-mono text-[9.5px] font-bold ${riskBadge(inv.risk_score)}`}>
                            {inv.risk_score}/100
                          </span>
                          {inv.linked_case_code && (
                            <span className="rounded bg-sky-950/70 border border-sky-500/40 px-1 py-0.2 font-mono text-[9px] text-sky-200">
                              {inv.linked_case_code}
                            </span>
                          )}
                        </div>
                        <div className="text-[11px] font-bold text-white truncate mt-0.5">{inv.target_handle}</div>
                        <div className="text-[10px] text-slate-400 line-clamp-2 mt-0.5">{inv.summary}</div>
                        <div className="text-[9.5px] text-slate-500 mt-0.5">
                          {inv.target_kind} · {formatRelativeTime(inv.created_at)}
                        </div>
                      </button>

                      {confirmDeleteId === inv.id ? (
                        <div className="flex items-center gap-1 shrink-0">
                          <button
                            type="button"
                            disabled={deleteMut.isPending}
                            onClick={() => deleteMut.mutate(inv.id)}
                            className="rounded bg-rose-600 px-1.5 py-0.5 text-[9.5px] font-bold text-white hover:bg-rose-500"
                          >
                            Oui
                          </button>
                          <button
                            type="button"
                            onClick={() => setConfirmDeleteId(null)}
                            className="rounded bg-slate-800 px-1.5 py-0.5 text-[9.5px] text-slate-300 hover:bg-slate-700"
                          >
                            Non
                          </button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteId(inv.id)}
                          aria-label={`Supprimer ${inv.case_code}`}
                          className="p-1 text-slate-500 hover:text-rose-400 shrink-0"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      )}
                    </div>

                    {verif && (
                      <div
                        className={`rounded px-2 py-1 text-[9.5px] font-mono ${
                          verif.valid
                            ? "bg-emerald-950/50 border border-emerald-500/35 text-emerald-200"
                            : "bg-rose-950/50 border border-rose-500/40 text-rose-200"
                        }`}
                      >
                        {verif.valid ? `✓ SHA-256 intègre (${verif.actual_sha256.slice(0, 14)}…)` : `✗ ${verif.reason}`}
                      </div>
                    )}

                    <div className="flex flex-wrap gap-1 pt-1 border-t border-slate-800/80">
                      <button
                        type="button"
                        disabled={loadDetailMut.isPending}
                        onClick={() => loadDetailMut.mutate(inv.id)}
                        className="inline-flex items-center gap-1 rounded bg-violet-950/60 border border-violet-500/40 px-1.5 py-0.5 text-[10px] font-bold text-violet-200 hover:bg-violet-900/60"
                      >
                        <FolderOpen className="h-2.5 w-2.5" /> Ouvrir
                      </button>
                      <button
                        type="button"
                        onClick={() => verifyMut.mutate(inv.id)}
                        className="inline-flex items-center gap-1 rounded bg-emerald-950/50 border border-emerald-500/35 px-1.5 py-0.5 text-[10px] font-bold text-emerald-200 hover:bg-emerald-900/50"
                        title="Vérifier l'empreinte SHA-256 du bundle disque"
                      >
                        <ShieldCheck className="h-2.5 w-2.5" /> SHA
                      </button>
                      <a
                        href={`/api/socmint/${inv.id}/report`}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-bold text-slate-200 hover:bg-slate-700"
                      >
                        <Printer className="h-2.5 w-2.5" /> A4
                      </a>
                      <button
                        type="button"
                        onClick={() => setAttachTargetId(attachTargetId === inv.id ? null : inv.id)}
                        className="inline-flex items-center gap-1 rounded border border-sky-500/40 bg-sky-950/40 px-1.5 py-0.5 text-[10px] font-bold text-sky-200 hover:bg-sky-900/50"
                      >
                        <FolderPlus className="h-2.5 w-2.5" /> {inv.case_id ? "Dossier ✓" : "Dossier"}
                      </button>
                      {inv.case_id && (
                        <button
                          type="button"
                          onClick={() => detachCaseMut.mutate(inv.id)}
                          title="Détacher du dossier SDAT"
                          className="inline-flex items-center gap-0.5 rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[10px] text-slate-400 hover:text-rose-300"
                        >
                          <Unlink className="h-2.5 w-2.5" />
                        </button>
                      )}
                    </div>

                    {attachTargetId === inv.id && (
                      <div className="pt-1.5 space-y-1.5">
                        {casesQuery.isError ? (
                          <div className="text-[10px] text-rose-300">Erreur chargement dossiers.</div>
                        ) : (
                          <>
                            <select
                              aria-label="Sélectionner un dossier SDAT"
                              value={cardSelectedCase}
                              onChange={(e) =>
                                setSelectedCaseByInv((prev) => ({ ...prev, [inv.id]: e.target.value }))
                              }
                              className="w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[10.5px] text-white"
                            >
                              <option value="">— Choisir un dossier —</option>
                              {(casesQuery.data || []).map((c) => (
                                <option key={c.id} value={c.id}>
                                  {c.code_ref} · {c.title}
                                </option>
                              ))}
                            </select>
                            <button
                              type="button"
                              disabled={!cardSelectedCase || attachCaseMut.isPending}
                              onClick={() => attachCaseMut.mutate({ invId: inv.id, caseId: Number(cardSelectedCase) })}
                              className="w-full rounded bg-sky-600 py-1 text-[10.5px] font-bold text-white hover:bg-sky-500 disabled:opacity-45"
                            >
                              Sceller &amp; Rattacher au Dossier
                            </button>
                          </>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
