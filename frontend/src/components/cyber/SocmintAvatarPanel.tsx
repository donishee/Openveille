import { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  ExternalLink,
  Eye,
  Fingerprint,
  FolderPlus,
  Loader2,
  Printer,
  Radio,
  ScanFace,
  ScanSearch,
  Search,
  Sparkles,
  Trash2,
  Upload,
  UserCheck,
  UserSearch,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import type { AvatarForensicsResponse, UsernameHuntResponse } from "../../types/api";
import { formatRelativeTime, getCleanArticleUrl } from "../../utils/safe";
import {
  ChronobiologySubpanel,
  SocmintNetworksAndCibSubpanel,
  StylometrySubpanel,
} from "./SocmintForensicsSubpanels";

type SocmintTab = "username" | "avatar" | "socmint_net" | "stylometry" | "chrono";

export function SocmintAvatarPanel({
  onSwitchToVerifyTab,
}: {
  onSwitchToVerifyTab?: () => void;
}) {
  const pushToast = useDeskStore((s) => s.pushToast);
  const qc = useQueryClient();

  const [subTab, setSubTab] = useState<SocmintTab>("username");

  // 1. Chasseur de pseudos 62 plateformes
  const [handleInput, setHandleInput] = useState("");
  const [includeMutations, setIncludeMutations] = useState(false);
  const [huntRes, setHuntRes] = useState<UsernameHuntResponse | null>(null);

  // 2. Autopsie Forensique d'Avatar (StyleGAN Bellingcat + pHash)
  const [avatarUrlInput, setAvatarUrlInput] = useState("");
  const [avatarLabel, setAvatarLabel] = useState("");
  const [avatarRes, setAvatarRes] = useState<AvatarForensicsResponse | null>(null);

  // 3. Stylométrie prefill (quand envoyé depuis Telegram)
  const [styloPrefill, setStyloPrefill] = useState("");

  // 4. Rattachement Dossier depuis l'historique
  const [attachTargetId, setAttachTargetId] = useState<number | null>(null);
  const [selectedCaseId, setSelectedCaseId] = useState<string>("");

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
    mutationFn: (overrideHandle?: string) =>
      api.runSocmintUsernameHunt({
        username: (overrideHandle ?? handleInput).trim(),
        include_mutations: includeMutations,
        save_investigation: true,
      }),
    onSuccess: (res) => {
      setHuntRes(res);
      setHandleInput(res.username);
      refreshHistory();
      pushToast(
        `Chasse '@${res.username}' : ${res.hits_count} profil(s) trouvé(s) sur ${res.platforms_checked} testés.`,
        res.hits_count > 0 ? "success" : "warning"
      );
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const avatarUrlMut = useMutation({
    mutationFn: ({ url, label }: { url: string; label: string }) =>
      api.analyzeSocmintAvatarUrl(url.trim(), label.trim() || "Avatar suspect"),
    onSuccess: (res) => {
      setAvatarRes(res);
      setSubTab("avatar");
      refreshHistory();
      pushToast(res.verdict, res.overall_risk >= 55 ? "warning" : "success");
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
      setAvatarRes(res);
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

  const attachCaseMut = useMutation({
    mutationFn: ({ invId, caseId }: { invId: number; caseId: number }) =>
      api.attachSocmintToCase(invId, caseId, "Enquête SOCMINT / Anti-Avatar rattachée"),
    onSuccess: () => {
      setAttachTargetId(null);
      refreshHistory();
      qc.invalidateQueries({ queryKey: ["cases"] });
      pushToast("Enquête SOCMINT rattachée au Dossier SDAT (Timeline mise à jour).", "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const deleteMut = useMutation({
    mutationFn: (id: number) => api.deleteSocmintInvestigation(id),
    onSuccess: () => {
      refreshHistory();
      pushToast("Enquête SOCMINT supprimée.", "info");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const pivotUsername = (handle: string) => {
    const clean = handle.trim().replace(/^@/, "");
    setHandleInput(clean);
    setSubTab("username");
    huntMut.mutate(clean);
  };

  const pivotAvatar = (url: string, label: string) => {
    setAvatarUrlInput(url);
    setAvatarLabel(label);
    setSubTab("avatar");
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
            Centre SOCMINT &amp; Démasquage de Comptes Avatars V9.0 (0 Clé API · 100 % CPU)
          </h2>
          <p className="text-[11px] text-slate-400 mt-0.5">
            Démasquez les <strong>faux comptes, trolls et réseaux coordonnés</strong> en croisant 5 preuves : <strong>Chasseur 62 plateformes</strong> (Maigret/Blackbird), <strong>Autopsie Visage IA StyleGAN</strong> (grille Bellingcat + clustering pHash), <strong>SOCMINT Telegram / Fils / CIB</strong>, <strong>Stylométrie Forensique</strong> (Burrows&apos; Delta) et <strong>Chronobiologie 24h × 7j</strong> (vrai fuseau horaire).
          </p>
        </div>

        {/* 5 ateliers SOCMINT & Anti-Avatar */}
        <div className="flex flex-wrap gap-1.5">
          {[
            { id: "username", label: "1. Chasseur Pseudos (62 sites)", icon: UserSearch },
            { id: "avatar", label: "2. Autopsie Avatar (StyleGAN IA)", icon: ScanFace },
            { id: "socmint_net", label: "3. SOCMINT Telegram, Fils & CIB", icon: Radio },
            { id: "stylometry", label: "4. Stylométrie (Qui écrit ?)", icon: Fingerprint },
            { id: "chrono", label: "5. Chronobiologie & Fuseau Réel", icon: Clock },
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
                    onChange={(e) => setHandleInput(e.target.value)}
                    placeholder="Pseudo du compte avatar (ex: ahmed_djib99 ou @pseudo)..."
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
                </div>
                <label className="inline-flex items-center gap-2 text-[11px] text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={includeMutations}
                    onChange={(e) => setIncludeMutations(e.target.checked)}
                    className="rounded border-slate-600 bg-slate-900 accent-violet-500"
                  />
                  <span>Inclure les <strong>mutations automatiques</strong> (`_`, `.`, `253`, `dj`, sans chiffres) sur les réseaux principaux</span>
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
                      {/* Pivots récursifs découverts dans les bios */}
                      {(huntRes.discovered_pivots.secondary_handles.length > 0 ||
                        huntRes.discovered_pivots.emails.length > 0 ||
                        huntRes.mutations_suggested.length > 0) && (
                        <div className="rounded-xl border border-cyan-500/30 bg-slate-900/80 p-3.5 space-y-2 text-[11px]">
                          <div className="font-extrabold text-cyan-300 uppercase">Pivots Récursifs &amp; Variantes</div>
                          {huntRes.discovered_pivots.secondary_handles.length > 0 && (
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="text-slate-400">Pseudos liés détectés dans les bios :</span>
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
                                <span key={em} className="rounded bg-emerald-950/60 border border-emerald-500/40 px-2 py-0.5 font-mono text-emerald-200">
                                  {em}
                                </span>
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
                        <div className="flex items-center justify-between text-xs">
                          <strong className="text-white">
                            {huntRes.hits_count} profil(s) confirmé(s) sur {huntRes.platforms_checked} testés pour <span className="text-violet-300">@{huntRes.username}</span>
                          </strong>
                          {huntRes.investigation && (
                            <a
                              href={`/api/socmint/${huntRes.investigation.id}/report`}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-slate-800"
                            >
                              <Printer className="h-3 w-3" /> Rapport A4
                            </a>
                          )}
                        </div>

                        {huntRes.hits.length === 0 ? (
                          <p className="text-xs text-slate-400">
                            Aucun profil public trouvé sous ce pseudo exact : c&apos;est souvent le signe d&apos;un <strong>compte jetable/avatar isolé</strong>. Essayez les variantes ci-dessus ou basculez sur l&apos;<strong>Autopsie Avatar</strong> et la <strong>Stylométrie</strong>.
                          </p>
                        ) : (
                          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                            {huntRes.hits.map((h, i) => (
                              <div key={i} className="rounded-xl border border-slate-800 bg-slate-950/85 p-3 space-y-2 flex flex-col justify-between">
                                <div className="flex items-start gap-2.5">
                                  {h.avatar_url ? (
                                    <img
                                      src={`/api/media/proxy?url=${encodeURIComponent(h.avatar_url)}`}
                                      alt={h.display_name}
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
                                  </div>
                                </div>

                                <div className="flex flex-wrap items-center gap-1.5 pt-1 border-t border-slate-800/80">
                                  <a
                                    href={getCleanArticleUrl(h.url)}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="inline-flex items-center gap-1 rounded bg-slate-800 px-2 py-1 text-[10.5px] font-semibold text-slate-200 hover:bg-slate-700"
                                  >
                                    Ouvrir profil <ExternalLink className="h-3 w-3" />
                                  </a>
                                  {h.avatar_url && (
                                    <>
                                      <button
                                        type="button"
                                        onClick={() => pivotAvatar(h.avatar_url, `${h.platform}:@${h.username}`)}
                                        className="inline-flex items-center gap-1 rounded bg-amber-600/85 px-2 py-1 text-[10.5px] font-bold text-white hover:bg-amber-500"
                                      >
                                        <ScanFace className="h-3 w-3" /> Test StyleGAN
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
                            ))}
                          </div>
                        )}
                      </div>
                    </>
                  )}
                </div>
              )}
            </div>
          )}

          {/* ATELIER 2 : AUTOPSIE FORENSIQUE D'AVATAR (STYLEGAN BELLINGCAT + CLUSTERING pHash) */}
          {subTab === "avatar" && (
            <div className="space-y-4">
              <div className="rounded-xl border border-amber-500/35 bg-slate-900/80 p-4 space-y-3">
                <div>
                  <h3 className="text-xs font-extrabold uppercase tracking-wider text-amber-300 flex items-center gap-1.5">
                    <ScanFace className="h-4 w-4" />
                    Autopsie Forensique d&apos;Avatar (Visage IA StyleGAN Bellingcat + Clustering Multi-Comptes pHash)
                  </h3>
                  <p className="text-[11px] text-slate-400">
                    Déposez la photo de profil d&apos;un compte suspect (ou collez son URL) : superpose la <strong>grille d&apos;alignement oculaire fixe StyleGAN</strong> (si les deux pupilles tombent dans les cibles roses = forte probabilité de visage généré par IA), vérifie <strong>FFT / EXIF / C2PA</strong> et cherche si le même avatar a déjà servi sur un autre faux compte SDAT.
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
                      onChange={(e) => setAvatarLabel(e.target.value)}
                      placeholder="Nom / @pseudo du compte suspect (ex: fb:Jean_Djib)..."
                      className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-white"
                    />
                    <div className="flex gap-2">
                      <input
                        type="url"
                        value={avatarUrlInput}
                        onChange={(e) => setAvatarUrlInput(e.target.value)}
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
                    <span className="text-[10px] text-slate-400">JPG / PNG / WebP</span>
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
                    {avatarRes.avatar_url && (
                      <button
                        type="button"
                        disabled={sendAvatarToVerifyMut.isPending}
                        onClick={() => sendAvatarToVerifyMut.mutate(avatarRes.avatar_url)}
                        className="inline-flex items-center gap-1 rounded-lg bg-cyan-600 px-3 py-1 text-[11px] font-bold text-white hover:bg-cyan-500"
                      >
                        <ScanSearch className="h-3.5 w-3.5" /> Retrouver photo volée (TinEye/Yandex/Lens)
                      </button>
                    )}
                  </div>

                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div className="rounded-lg border border-slate-800 bg-black p-2.5 space-y-1.5">
                      <div className="text-[11px] font-bold text-slate-300">Avatar original ({avatarRes.geometry.width}×{avatarRes.geometry.height})</div>
                      <img
                        src={`/api/socmint/${avatarRes.investigation.id}/asset/${avatarRes.avatar_asset}`}
                        alt="Avatar original"
                        className="max-h-72 mx-auto rounded object-contain"
                      />
                    </div>
                    <div className="rounded-lg border border-rose-500/35 bg-black p-2.5 space-y-1.5">
                      <div className="text-[11px] font-bold text-rose-300 flex items-center gap-1">
                        <Eye className="h-3.5 w-3.5" /> Grille Oculaire StyleGAN (Méthode Bellingcat)
                      </div>
                      <img
                        src={`/api/socmint/${avatarRes.investigation.id}/asset/${avatarRes.grid_asset}`}
                        alt="Grille StyleGAN"
                        className="max-h-72 mx-auto rounded object-contain"
                      />
                      <p className="text-[10px] text-slate-400">
                        Si les 2 pupilles tombent exactement dans les cercles roses (37% / 63% à 47% hauteur), le visage a une signature géométrique typique de <strong>StyleGAN / ThisPersonDoesNotExist</strong>.
                      </p>
                    </div>
                  </div>

                  {avatarRes.cluster_matches.length > 0 && (
                    <div className="rounded-lg border border-rose-500/50 bg-rose-950/35 p-3 space-y-1.5 text-xs text-rose-100">
                      <div className="font-extrabold">⚠ CLUSTERING MULTI-COMPTES (pHash DCT) : Avatar déjà vu dans la base SDAT !</div>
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
              onSendTextToStylometry={(txt) => {
                setStyloPrefill(txt);
                setSubTab("stylometry");
              }}
            />
          )}

          {/* ATELIER 4 : STYLOMÉTRIE FORENSIQUE */}
          {subTab === "stylometry" && (
            <StylometrySubpanel key={styloPrefill.slice(0, 24)} initialUnknownText={styloPrefill} onSaved={refreshHistory} />
          )}

          {/* ATELIER 5 : CHRONOBIOLOGIE 24h × 7j & FUSEAU RÉEL */}
          {subTab === "chrono" && <ChronobiologySubpanel onSaved={refreshHistory} />}
        </div>

        {/* Colonne droite : Historique Enquêtes SOCMINT & Rattachement Dossier */}
        <aside className="rounded-xl border border-slate-800 bg-slate-900/75 p-3 space-y-2.5 h-fit">
          <h3 className="text-xs font-extrabold uppercase tracking-wider text-slate-300">
            Historique SOCMINT ({historyQuery.data?.length ?? 0})
          </h3>
          {(historyQuery.data || []).length === 0 ? (
            <p className="text-[11px] text-slate-500">Aucune enquête SOCMINT enregistrée.</p>
          ) : (
            <div className="space-y-2 max-h-[680px] overflow-y-auto pr-1">
              {(historyQuery.data || []).map((inv) => (
                <div key={inv.id} className="rounded-lg border border-slate-800 bg-slate-950/80 p-2.5 space-y-1.5">
                  <div className="flex items-start justify-between gap-1.5">
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5 text-[10px]">
                        <span className="font-mono font-bold text-violet-300">{inv.case_code}</span>
                        <span className={`rounded border px-1 py-0.2 font-mono text-[9.5px] font-bold ${riskBadge(inv.risk_score)}`}>
                          {inv.risk_score}/100
                        </span>
                      </div>
                      <div className="text-[11px] font-bold text-white truncate mt-0.5">{inv.target_handle}</div>
                      <div className="text-[10px] text-slate-400 line-clamp-2 mt-0.5">{inv.summary}</div>
                      <div className="text-[9.5px] text-slate-500 mt-0.5">{inv.target_kind} · {formatRelativeTime(inv.created_at)}</div>
                    </div>
                    <button
                      type="button"
                      onClick={() => deleteMut.mutate(inv.id)}
                      aria-label={`Supprimer ${inv.case_code}`}
                      className="p-1 text-slate-500 hover:text-rose-400 shrink-0"
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  </div>

                  <div className="flex flex-wrap gap-1 pt-1 border-t border-slate-800/80">
                    <a
                      href={`/api/socmint/${inv.id}/report`}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 rounded bg-slate-800 px-2 py-0.5 text-[10px] font-bold text-slate-200 hover:bg-slate-700"
                    >
                      <Printer className="h-2.5 w-2.5" /> Rapport A4
                    </a>
                    <button
                      type="button"
                      onClick={() => setAttachTargetId(attachTargetId === inv.id ? null : inv.id)}
                      className="inline-flex items-center gap-1 rounded border border-sky-500/40 bg-sky-950/40 px-2 py-0.5 text-[10px] font-bold text-sky-200 hover:bg-sky-900/50"
                    >
                      <FolderPlus className="h-2.5 w-2.5" /> {inv.case_id ? "Dossier ✓" : "Dossier"}
                    </button>
                  </div>

                  {attachTargetId === inv.id && (
                    <div className="pt-1.5 space-y-1.5">
                      <select
                        aria-label="Sélectionner un dossier SDAT"
                        value={selectedCaseId}
                        onChange={(e) => setSelectedCaseId(e.target.value)}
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
                        disabled={!selectedCaseId || attachCaseMut.isPending}
                        onClick={() => attachCaseMut.mutate({ invId: inv.id, caseId: Number(selectedCaseId) })}
                        className="w-full rounded bg-sky-600 py-1 text-[10.5px] font-bold text-white hover:bg-sky-500 disabled:opacity-45"
                      >
                        Rattacher à la Timeline
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
