import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Archive,
  ArrowDown,
  ArrowUp,
  BookOpen,
  Check,
  CheckCircle2,
  Copy,
  FileDown,
  GitCompare,
  History,
  Loader2,
  Pencil,
  Printer,
  RefreshCw,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  Wand2,
  XCircle,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import type {
  AiWindowHours,
  BulletinArticle,
  BulletinTop10Response,
  Top10SuggestionItem,
} from "../../types/api";
import { NATO_OPTIONS, SDAT_RUBRIQUES, formatRelativeTime } from "../../utils/safe";
import { ModalDialog } from "../ui/ModalDialog";

function getDefaultSdatEdition(): string {
  const hour = new Date().getHours();
  return hour < 14 ? "Mi-Journée" : "Soirée";
}

function getDefaultTop10Hours(edition: string): AiWindowHours {
  return edition === "Soirée" ? 24 : 12;
}

function normalizeEditionKey(ed: string): string {
  return (
    ed
      .normalize("NFKD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "_")
      .replace(/^_+|_+$/g, "") || "mi_journee"
  );
}

function normalizeEditionValue(raw?: string): string {
  const v = (raw || "").trim();
  if (!v) return getDefaultSdatEdition();
  if (v === "Soir") return "Soirée";
  return v;
}

export function BulletinAtelierView() {
  const [tab, setTab] = useState<"atelier" | "archives" | "compare" | "audit">("atelier");
  const [validatedOnly, setValidatedOnly] = useState(false);
  const [edition, setEdition] = useState<string>(() => getDefaultSdatEdition());
  const [period, setPeriod] = useState("all");
  const [density, setDensity] = useState("complet");
  const [chiefNote, setChiefNote] = useState("");
  const [editingId, setEditingId] = useState<number | null>(null);
  const [editDraft, setEditDraft] = useState({
    bulletin_title_override: "",
    bulletin_summary_override: "",
    analyst_note: "",
    reliability_score: "",
  });

  // Modale confirmation archivage — désétoilage activé par défaut entre Mi-Journée (12h) et Soirée
  const [archiveModalOpen, setArchiveModalOpen] = useState(false);
  const [unstarAfter, setUnstarAfter] = useState(true);
  const [deleteArchiveId, setDeleteArchiveId] = useState<number | null>(null);

  // Comparateur d'éditions
  const [leftArchiveId, setLeftArchiveId] = useState<number | "">("");
  const [rightArchiveId, setRightArchiveId] = useState<number | "">("");

  // R4. Pré-sélection Intelligente « Top 10 Revue »
  const [top10Hours, setTop10Hours] = useState<AiWindowHours>(() =>
    getDefaultTop10Hours(getDefaultSdatEdition())
  );
  const top10HoursManualRef = useRef(false);
  const [top10Data, setTop10Data] = useState<BulletinTop10Response | null>(null);
  const [top10Loading, setTop10Loading] = useState(false);
  const [top10Error, setTop10Error] = useState<{ status: number; message: string } | null>(null);
  const [decidingIds, setDecidingIds] = useState<Set<number>>(new Set());
  const top10ReqSeqRef = useRef(0);

  const analystRole = useDeskStore((s) => s.analystRole);
  const chiefPinRequired = useDeskStore((s) => s.chiefPinRequired);
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const selectArticle = useDeskStore((s) => s.selectArticle);
  const pushToast = useDeskStore((s) => s.pushToast);
  const queryClient = useQueryClient();

  // Le filtre « Validées Chef uniquement » n'a de sens qu'en mode multi-rôles (SDAT_CHIEF_PIN actif)
  const effectiveValidatedOnly = chiefPinRequired && validatedOnly;

  const auditQuery = useQuery({
    queryKey: ["audit-logs"],
    enabled: tab === "audit",
    queryFn: () => api.getAuditLogs(100),
  });

  const workflowMut = useMutation({
    mutationFn: ({ id, status }: { id: number; status: "proposed" | "validated" | "rejected" }) =>
      api.updateArticleWorkflow(id, status),
    onSuccess: (_res, vars) => {
      queryClient.invalidateQueries({ queryKey: ["article", vars.id] });
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      queryClient.invalidateQueries({ queryKey: ["stats"] });
      queryClient.invalidateQueries({ queryKey: ["bulletin"] });
      queryClient.invalidateQueries({ queryKey: ["audit-logs"] });
      pushToast("Validation SDAT mise à jour.", "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const starredQuery = useQuery({
    queryKey: ["bulletin", period, effectiveValidatedOnly],
    queryFn: () => api.getBulletinStarred(period, effectiveValidatedOnly),
  });

  const archivesQuery = useQuery({
    queryKey: ["bulletin-archives"],
    queryFn: () => api.getBulletinArchives(),
  });

  const compareQuery = useQuery({
    queryKey: ["bulletin-compare", leftArchiveId, rightArchiveId],
    enabled: typeof leftArchiveId === "number" && typeof rightArchiveId === "number" && leftArchiveId !== rightArchiveId,
    queryFn: () => api.compareArchives(leftArchiveId as number, rightArchiveId as number),
  });

  useEffect(() => {
    const d = starredQuery.data?.draft;
    if (d) {
      const nextEd = normalizeEditionValue(d.edition);
      setEdition(nextEd);
      if (!top10HoursManualRef.current) {
        setTop10Hours(getDefaultTop10Hours(nextEd));
      }
      setDensity(d.density_mode || "complet");
      setChiefNote(d.chief_note || "");
    }
  }, [starredQuery.data?.draft?.chief_note, starredQuery.data?.draft?.edition]);

  // Lecture passive du cache R4 Top 10 (0 appel IA automatique)
  useEffect(() => {
    if (tab !== "atelier") return;
    const seq = ++top10ReqSeqRef.current;
    const cacheKey = `r4_top10:${top10Hours}h:${normalizeEditionKey(edition)}`;
    setTop10Error(null);
    let cancelled = false;
    api
      .getAiModuleCache<BulletinTop10Response>("r4_top10", cacheKey)
      .then((res) => {
        if (cancelled || top10ReqSeqRef.current !== seq) return;
        if (res.cached && res.data) {
          setTop10Data(res.data);
        } else {
          setTop10Data(null);
        }
      })
      .catch(() => {
        // Lookup passif silencieux
      });
    return () => {
      cancelled = true;
    };
  }, [tab, top10Hours, edition]);

  const handleSuggestTop10 = useCallback(
    async (forceRefresh = false) => {
      const seq = ++top10ReqSeqRef.current;
      setTop10Loading(true);
      setTop10Error(null);
      try {
        const res = await api.suggestBulletinTop10(top10Hours, edition, forceRefresh);
        if (top10ReqSeqRef.current !== seq) return;
        setTop10Data(res);
        if (forceRefresh) {
          pushToast("Pré-sélection Top 10 IA actualisée.", "success");
        } else if (!res.cached) {
          pushToast(
            `${res.suggestions.length} dépêche(s) incontournable(s) pré-sélectionnée(s) sur ${top10Hours}h.`,
            "success"
          );
        }
      } catch (err) {
        if (top10ReqSeqRef.current !== seq) return;
        if (err instanceof ApiError) {
          setTop10Error({ status: err.status, message: err.message });
          if (err.status === 503) pushToast(err.message, "warning");
        } else {
          setTop10Error({
            status: 502,
            message: err instanceof Error ? err.message : "Erreur lors de la suggestion Top 10 IA.",
          });
        }
      } finally {
        if (top10ReqSeqRef.current === seq) {
          setTop10Loading(false);
        }
      }
    },
    [top10Hours, edition, pushToast]
  );

  const handleDecideTop10 = useCallback(
    async (item: Top10SuggestionItem, decision: "accept" | "reject") => {
      setDecidingIds((prev) => new Set(prev).add(item.article_id));
      try {
        await api.decideBulletinTop10(item.article_id, {
          decision,
          rubrique: decision === "accept" ? item.rubrique : undefined,
          cache_key: top10Data?.cache_key,
        });
        const nextStatus = decision === "accept" ? "accepted" : "rejected";
        setTop10Data((prev) =>
          prev
            ? {
                ...prev,
                suggestions: prev.suggestions.map((s) =>
                  s.article_id === item.article_id ? { ...s, decision: nextStatus } : s
                ),
              }
            : prev
        );
        if (decision === "accept") {
          queryClient.invalidateQueries({ queryKey: ["bulletin"] });
          queryClient.invalidateQueries({ queryKey: ["articles"] });
          queryClient.invalidateQueries({ queryKey: ["stats"] });
          queryClient.invalidateQueries({ queryKey: ["audit-logs"] });
          pushToast(`Dépêche #${item.article_id} validée et ajoutée à la rubrique SDAT.`, "success");
        } else {
          queryClient.invalidateQueries({ queryKey: ["audit-logs"] });
          pushToast(`Suggestion #${item.article_id} écartée.`, "info");
        }
      } catch (err) {
        pushToast(err instanceof Error ? err.message : "Échec de la décision Top 10.", "error");
      } finally {
        setDecidingIds((prev) => {
          const next = new Set(prev);
          next.delete(item.article_id);
          return next;
        });
      }
    },
    [top10Data?.cache_key, queryClient, pushToast]
  );

  const groupedTop10 = useMemo(() => {
    const suggestions = top10Data?.suggestions ?? [];
    if (suggestions.length === 0) return [];
    const byRubrique = new Map<string, Top10SuggestionItem[]>();
    for (const r of SDAT_RUBRIQUES) {
      byRubrique.set(r, []);
    }
    const extra: Top10SuggestionItem[] = [];
    for (const item of suggestions) {
      const bucket = byRubrique.get(item.rubrique);
      if (bucket) {
        bucket.push(item);
      } else {
        extra.push(item);
      }
    }
    const groups = Array.from(byRubrique.entries())
      .filter(([, list]) => list.length > 0)
      .map(([rubrique, list]) => ({
        rubrique,
        items: [...list].sort((a, b) => a.priorite_rang - b.priorite_rang),
      }));
    if (extra.length > 0) {
      groups.push({
        rubrique: "Autres propositions",
        items: [...extra].sort((a, b) => a.priorite_rang - b.priorite_rang),
      });
    }
    return groups;
  }, [top10Data?.suggestions]);

  const saveDraftMut = useMutation({
    mutationFn: () =>
      api.saveBulletinDraft({ edition, period_filter: period, density_mode: density, chief_note: chiefNote }),
    onSuccess: () => pushToast("Paramètres et note Chef de Veille enregistrés.", "success"),
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const prepareMut = useMutation({
    mutationFn: () => api.prepareAllBulletin(period),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["bulletin"] });
      pushToast(res.message, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const aiChiefMut = useMutation({
    mutationFn: () => api.draftChiefNoteAi(edition, period),
    onSuccess: (res) => {
      setChiefNote(res.chief_note);
      pushToast("Note Chef de Veille pré-rédigée par l'IA (pensez à relire et enregistrer).", "success");
    },
    onError: (e: Error) => pushToast(e.message, "warning"),
  });

  const updateMetaMut = useMutation({
    mutationFn: ({ id, payload }: { id: number; payload: Record<string, unknown> }) =>
      api.updateBulletinMeta(id, payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["bulletin"] });
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      pushToast("Dépêche mise à jour.", "success");
      setEditingId(null);
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const reorderMut = useMutation({
    mutationFn: (ids: number[]) => api.reorderBulletin(ids),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["bulletin"] }),
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const archiveMut = useMutation({
    mutationFn: () =>
      api.archiveBulletin({
        edition,
        period_filter: period,
        density_mode: density,
        chief_note: chiefNote,
        unstar_after: unstarAfter,
      }),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["bulletin"] });
      queryClient.invalidateQueries({ queryKey: ["bulletin-archives"] });
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      queryClient.invalidateQueries({ queryKey: ["stats"] });
      setArchiveModalOpen(false);
      pushToast(`Édition archivée avec succès (${res.ref_code}).`, "success");
      setTab("archives");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const deleteArchiveMut = useMutation({
    mutationFn: (id: number) => api.deleteBulletinArchive(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["bulletin-archives"] });
      setDeleteArchiveId(null);
      pushToast("Archive supprimée.", "info");
    },
  });

  const sendDigestMut = useMutation({
    mutationFn: () => api.sendDigestNow(edition, period),
    onSuccess: (res) => {
      pushToast(`Diffusion envoyée sur ${res.sent}/${res.channels_targeted} canal(aux).`, res.sent > 0 ? "success" : "warning");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const rawItems = starredQuery.data?.items ?? [];
  const items = rawItems;
  const quality = starredQuery.data?.quality;
  const archives = archivesQuery.data ?? [];

  const moveItem = (idx: number, dir: -1 | 1) => {
    const target = idx + dir;
    if (target < 0 || target >= items.length) return;
    const copy = items.map((i) => i.id);
    [copy[idx], copy[target]] = [copy[target], copy[idx]];
    reorderMut.mutate(copy);
  };

  const openEdit = (art: BulletinArticle) => {
    if (editingId === art.id) {
      setEditingId(null);
      return;
    }
    setEditingId(art.id);
    setEditDraft({
      bulletin_title_override: art.bulletin_title_override || art.display_title,
      bulletin_summary_override: art.bulletin_summary_override || art.display_content,
      analyst_note: art.analyst_note || "",
      reliability_score: art.reliability_score || "",
    });
  };

  const handleCopyMessaging = async () => {
    try {
      const res = await api.getMessagingSummary(edition, period);
      await navigator.clipboard.writeText(res.summary);
      pushToast("Synthèse WhatsApp / Telegram copiée !", "success");
    } catch (e) {
      pushToast((e as Error).message, "error");
    }
  };

  const valParam = effectiveValidatedOnly ? "&validated_only=true" : "";
  const previewUrl = `/api/bulletin/preview?edition=${encodeURIComponent(edition)}&period=${encodeURIComponent(period)}&density=${encodeURIComponent(density)}${valParam}`;
  const docxUrl = `/api/bulletin/export/docx?edition=${encodeURIComponent(edition)}&period=${encodeURIComponent(period)}&density=${encodeURIComponent(density)}${valParam}`;

  return (
    <main className="flex-1 overflow-y-auto p-5 max-w-7xl mx-auto w-full space-y-5">
      {/* En-tête + Onglets */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-extrabold text-white flex items-center gap-2">
            <BookOpen className="h-5 w-5 text-amber-400" aria-hidden="true" />
            Atelier Revue de Presse Officielle SDAT
          </h1>
          <p className="text-xs text-slate-400 mt-0.5">
            Rédaction assistée, contrôle qualité pré-export, export Word/PDF A4 institutionnel, archivage figé et comparateur d&apos;éditions.
          </p>
        </div>

        <div role="tablist" className="flex rounded-xl border border-slate-800 bg-slate-900 p-1 gap-1">
          {[
            { id: "atelier" as const, label: `Atelier (${rawItems.length})`, icon: Pencil },
            { id: "archives" as const, label: `Archives (${archives.length})`, icon: Archive },
            { id: "compare" as const, label: "Comparateur", icon: GitCompare },
            { id: "audit" as const, label: "Journal Audit", icon: History },
          ].map((t) => {
            const Icon = t.icon;
            return (
              <button
                key={t.id}
                type="button"
                role="tab"
                aria-selected={tab === t.id}
                onClick={() => setTab(t.id)}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold ${
                  tab === t.id ? "bg-sky-600 text-white" : "text-slate-300 hover:text-white"
                }`}
              >
                <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                {t.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* ONGLET 1 : ATELIER */}
      {tab === "atelier" && (
        <div className="space-y-5">
          {/* Barre paramètres & actions */}
          <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2.5">
                <select
                  aria-label="Édition du bulletin"
                  value={edition}
                  onChange={(e) => {
                    const nextEd = e.target.value;
                    setEdition(nextEd);
                    if (!top10HoursManualRef.current) {
                      setTop10Hours(getDefaultTop10Hours(nextEd));
                    }
                  }}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs font-semibold text-slate-100"
                >
                  <option value="Mi-Journée">Revue de Mi-Journée (12h)</option>
                  <option value="Soirée">Revue de la Soirée</option>
                  <option value="Matinée">Édition Matinale</option>
                  <option value="Flash">Édition Spéciale Flash</option>
                </select>
                {chiefPinRequired && (
                  <button
                    type="button"
                    onClick={() => setValidatedOnly((v) => !v)}
                    aria-pressed={effectiveValidatedOnly}
                    title="Limiter l'atelier, l'aperçu A4 et l'export Word aux dépêches validées par le Chef de Service"
                    className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-semibold transition-colors ${
                      effectiveValidatedOnly
                        ? "border-emerald-500/50 bg-emerald-500/20 text-emerald-200"
                        : "border-slate-700 bg-slate-950 text-slate-300 hover:text-white"
                    }`}
                  >
                    <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{effectiveValidatedOnly ? "Validées Chef uniquement" : "Toutes les propositions"}</span>
                  </button>
                )}
                <select
                  aria-label="Période de sélection"
                  value={period}
                  onChange={(e) => setPeriod(e.target.value)}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                >
                  <option value="all">Toute la période</option>
                  <option value="12h">12 dernières heures</option>
                  <option value="24h">24 dernières heures</option>
                  <option value="48h">48 dernières heures</option>
                  <option value="7d">7 derniers jours</option>
                </select>
                <select
                  aria-label="Densité du document"
                  value={density}
                  onChange={(e) => setDensity(e.target.value)}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                >
                  <option value="complet">Mode Complet (6 paragraphes)</option>
                  <option value="executif">Mode Exécutif (2 paragraphes)</option>
                </select>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <div
                  role="group"
                  aria-label="Fenêtre d'analyse Top 10 IA"
                  className="inline-flex items-center rounded-[4px] border border-[#2f343c] bg-[#111418] p-0.5"
                >
                  {([6, 12, 24] as const).map((h) => (
                    <button
                      key={h}
                      type="button"
                      onClick={() => {
                        top10HoursManualRef.current = true;
                        setTop10Hours(h);
                      }}
                      aria-pressed={top10Hours === h}
                      className={`rounded-[3px] px-2 py-1 text-[11px] font-semibold ov-tabular transition-colors ${
                        top10Hours === h
                          ? "bg-[#4c90f0] text-white"
                          : "text-slate-300 hover:bg-[#252a31] hover:text-white"
                      }`}
                    >
                      {h}h
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  onClick={() => void handleSuggestTop10(false)}
                  disabled={top10Loading}
                  title={`Pré-sélectionner les 10 dépêches incontournables (${edition}, fenêtre ${top10Hours}h)`}
                  className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#4c90f0]/60 bg-[#162436] px-3 py-1.5 text-xs font-semibold text-[#8abbff] hover:border-[#4c90f0] hover:bg-[#1e334d] hover:text-white disabled:opacity-50 transition-colors"
                >
                  {top10Loading ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                  ) : (
                    <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                  )}
                  <span>Suggérer Top 10</span>
                </button>
                <button
                  type="button"
                  onClick={() => prepareMut.mutate()}
                  disabled={prepareMut.isPending}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-1.5 text-xs font-semibold text-sky-200 hover:bg-sky-500/25 disabled:opacity-50"
                >
                  <Wand2 className="h-3.5 w-3.5" aria-hidden="true" />
                  {prepareMut.isPending ? "Préparation..." : "Préparer tout"}
                </button>
                <button
                  type="button"
                  onClick={handleCopyMessaging}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-700"
                >
                  <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                  WhatsApp / TG
                </button>
                <a
                  href={previewUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-700"
                >
                  <Printer className="h-3.5 w-3.5" aria-hidden="true" />
                  Aperçu A4
                </a>
                <a
                  href={docxUrl}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-teal-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-teal-500"
                >
                  <FileDown className="h-3.5 w-3.5" aria-hidden="true" />
                  Word (.docx)
                </a>
                <button
                  type="button"
                  onClick={() => sendDigestMut.mutate()}
                  disabled={sendDigestMut.isPending}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/20 px-3 py-1.5 text-xs font-semibold text-indigo-200 hover:bg-indigo-500/30"
                >
                  <Send className="h-3.5 w-3.5" aria-hidden="true" />
                  Diffuser
                </button>
                <button
                  type="button"
                  onClick={() => setArchiveModalOpen(true)}
                  disabled={items.length === 0}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-amber-500 disabled:opacity-50"
                >
                  <Archive className="h-3.5 w-3.5" aria-hidden="true" />
                  Clôturer &amp; Archiver
                </button>
              </div>
            </div>

            {/* Quality Gate Pré-Export */}
            {quality && (
              <div
                className={`rounded-xl border p-3.5 ${
                  quality.status === "ready"
                    ? "border-emerald-500/40 bg-emerald-950/20"
                    : quality.status === "warning"
                      ? "border-amber-500/40 bg-amber-950/20"
                      : "border-rose-500/40 bg-rose-950/20"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                  <div className="flex items-center gap-2 text-xs font-bold">
                    {quality.status === "ready" ? (
                      <CheckCircle2 className="h-4 w-4 text-emerald-400" aria-hidden="true" />
                    ) : (
                      <AlertTriangle className="h-4 w-4 text-amber-400" aria-hidden="true" />
                    )}
                    <span className="text-slate-100">Quality Gate Pré-Export SDAT</span>
                  </div>
                  <span className="rounded-full bg-slate-950 px-2.5 py-0.5 text-xs font-extrabold text-sky-300">
                    Indice préparation : {quality.readiness_score} %
                  </span>
                </div>
                {quality.checks.length > 0 && (
                  <ul className="space-y-1 text-xs text-slate-300">
                    {quality.checks.map((ch) => (
                      <li key={ch.code} className="flex items-center gap-2">
                        <span
                          className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                            ch.severity === "error"
                              ? "bg-rose-400"
                              : ch.severity === "warning"
                                ? "bg-amber-400"
                                : "bg-sky-400"
                          }`}
                        />
                        <span>{ch.message}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            {/* Note Chef de Veille + IA */}
            <div>
              <div className="flex items-center justify-between mb-1.5">
                <label htmlFor="chief-note-input" className="text-xs font-bold text-slate-200">
                  Note d'Orientation du Chef de Veille (imprimée en tête de bulletin)
                </label>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => aiChiefMut.mutate()}
                    disabled={aiChiefMut.isPending || items.length === 0}
                    className="inline-flex items-center gap-1 rounded-md border border-violet-500/40 bg-violet-500/15 px-2.5 py-1 text-[11px] font-semibold text-violet-200 hover:bg-violet-500/25 disabled:opacity-50"
                  >
                    <Sparkles className="h-3 w-3" aria-hidden="true" />
                    Pré-rédiger via IA
                  </button>
                  <button
                    type="button"
                    onClick={() => saveDraftMut.mutate()}
                    className="rounded-md bg-slate-800 px-2.5 py-1 text-[11px] font-semibold text-slate-200 hover:bg-slate-700"
                  >
                    Enregistrer brouillon
                  </button>
                </div>
              </div>
              <textarea
                id="chief-note-input"
                rows={3}
                value={chiefNote}
                onChange={(e) => setChiefNote(e.target.value)}
                placeholder="Faits majeurs du quart, niveau de vigilance et points d'attention hiérarchie..."
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
              />
            </div>
          </div>

          {/* Panneau R4 : Pré-sélection Top 10 IA */}
          {(top10Loading || top10Error || top10Data) && (
            <section
              aria-label="Pré-sélection Top 10 IA"
              className="rounded-[4px] border border-[#4c90f0]/45 bg-[#16202c] p-4 space-y-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#252a31] pb-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <Sparkles className="h-4 w-4 text-[#4c90f0]" aria-hidden="true" />
                  <h2 className="text-xs font-bold uppercase tracking-wider text-[#8abbff]">
                    Pré-sélection Top 10 IA — {edition} ({top10Hours}h)
                  </h2>
                  {top10Data && (
                    <span
                      className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${
                        top10Data.cached
                          ? "border-emerald-700/50 bg-emerald-950/50 text-emerald-300"
                          : "border-[#4c90f0]/40 bg-[#162436] text-[#8abbff]"
                      }`}
                    >
                      {top10Data.cached ? "Cache" : "Analyse IA"}
                    </span>
                  )}
                  {top10Data?.cached_at && (
                    <span className="text-[11px] text-slate-400 ov-tabular">
                      {formatRelativeTime(top10Data.cached_at)}
                    </span>
                  )}
                </div>

                <div className="flex items-center gap-2">
                  {top10Data && (
                    <span className="text-[11px] text-slate-400 ov-tabular">
                      {top10Data.suggestions.length} proposition(s)
                    </span>
                  )}
                  <button
                    type="button"
                    disabled={top10Loading}
                    onClick={() => void handleSuggestTop10(true)}
                    className="inline-flex items-center gap-1 rounded-[4px] border border-[#2f343c] bg-[#1c2127] px-2.5 py-1 text-[11px] font-semibold text-slate-200 hover:border-[#4c90f0] hover:text-white disabled:opacity-50"
                  >
                    <RefreshCw className={`h-3 w-3 ${top10Loading ? "animate-spin" : ""}`} aria-hidden="true" />
                    <span>Actualiser</span>
                  </button>
                </div>
              </div>

              {top10Loading && !top10Data && (
                <div className="space-y-2 py-1" aria-busy="true">
                  <div className="flex items-center gap-2 text-xs text-[#8abbff]">
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-[#4c90f0]" aria-hidden="true" />
                    <span>
                      Sélection des 10 dépêches incontournables sur les titres et clusters ({top10Hours}h)…
                    </span>
                  </div>
                  <div className="h-14 animate-pulse rounded bg-[#111418] border border-[#252a31]" />
                  <div className="h-24 animate-pulse rounded bg-[#111418] border border-[#252a31]" />
                </div>
              )}

              {top10Error && (
                <div
                  role="alert"
                  className={`rounded-[4px] border p-3 flex items-start justify-between gap-2.5 ${
                    top10Error.status === 503 || top10Error.status === 400
                      ? "border-amber-600/50 bg-amber-950/40 text-amber-100"
                      : "border-rose-600/50 bg-rose-950/40 text-rose-100"
                  }`}
                >
                  <div className="flex items-start gap-2 min-w-0">
                    <ShieldAlert className="h-4 w-4 shrink-0 text-amber-400 mt-0.5" aria-hidden="true" />
                    <div className="space-y-0.5 text-xs">
                      <p className="font-bold">
                        {top10Error.status === 503
                          ? "Fournisseur IA désactivé ou indisponible (503)"
                          : top10Error.status === 400
                            ? "Aucune dépêche exploitable sur cette fenêtre (400)"
                            : `Erreur lors de la suggestion Top 10 (${top10Error.status})`}
                      </p>
                      <p className="opacity-90">{top10Error.message}</p>
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={top10Loading}
                    onClick={() => void handleSuggestTop10(false)}
                    className="shrink-0 inline-flex items-center gap-1 rounded-[4px] border border-slate-600 bg-[#1c2127] px-2.5 py-1 text-[11px] font-semibold text-slate-100 hover:border-[#4c90f0]"
                  >
                    <RefreshCw className="h-3 w-3" aria-hidden="true" />
                    Réessayer
                  </button>
                </div>
              )}

              {top10Data && (
                <div className="space-y-3">
                  {top10Data.edition_resume && (
                    <div className="rounded-[4px] border border-[#2f343c] bg-[#111418] px-3 py-2 text-xs text-slate-200 leading-relaxed">
                      {top10Data.edition_resume}
                    </div>
                  )}

                  {groupedTop10.length === 0 ? (
                    <p className="text-xs text-slate-400">
                      Aucune proposition retournée pour cette fenêtre.
                    </p>
                  ) : (
                    <div className="space-y-3">
                      {groupedTop10.map((group) => (
                        <div
                          key={group.rubrique}
                          className="rounded-[4px] border border-[#2f343c] bg-[#111418] p-3 space-y-2"
                        >
                          <div className="flex items-center justify-between gap-2 border-b border-[#252a31] pb-1.5">
                            <h3 className="text-[11px] font-bold uppercase tracking-wider text-amber-300">
                              {group.rubrique}
                            </h3>
                            <span className="text-[10px] text-slate-400 ov-tabular">
                              {group.items.length} dépêche(s)
                            </span>
                          </div>

                          <ul className="space-y-2">
                            {group.items.map((item) => {
                              const isBusy = decidingIds.has(item.article_id);
                              const isAccepted = item.decision === "accepted";
                              const isRejected = item.decision === "rejected";
                              const displayTitle =
                                item.title_fr || item.title || `Dépêche #${item.article_id}`;
                              return (
                                <li
                                  key={item.article_id}
                                  className={`rounded-[4px] border px-3 py-2.5 flex flex-wrap items-center justify-between gap-3 transition-colors ${
                                    isAccepted
                                      ? "border-[#238551]/60 bg-[#14291f]/50"
                                      : isRejected
                                        ? "border-[#252a31] bg-[#14181d] opacity-60"
                                        : "border-[#252a31] bg-[#1c2127]"
                                  }`}
                                >
                                  <div className="min-w-0 flex-1 space-y-1">
                                    <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                                      <span className="rounded-[3px] border border-[#4c90f0]/45 bg-[#162436] px-1.5 py-0.5 font-mono ov-tabular text-[10px] font-bold text-[#8abbff]">
                                        #{item.priorite_rang}
                                      </span>
                                      {item.source_name && (
                                        <span className="font-semibold text-sky-300">
                                          {item.source_name}
                                        </span>
                                      )}
                                      {item.published_at && (
                                        <span className="text-slate-400 ov-tabular">
                                          • {formatRelativeTime(item.published_at)}
                                        </span>
                                      )}
                                      {isAccepted && (
                                        <span className="rounded-[3px] border border-[#238551]/60 bg-[#14291f] px-1.5 py-0.5 text-[10px] font-semibold text-[#72ca9b]">
                                          Retenue
                                        </span>
                                      )}
                                      {isRejected && (
                                        <span className="rounded-[3px] border border-rose-500/40 bg-rose-950/40 px-1.5 py-0.5 text-[10px] font-semibold text-rose-300">
                                          Rejetée
                                        </span>
                                      )}
                                    </div>

                                    <div>
                                      <button
                                        type="button"
                                        onClick={() => {
                                          setActiveSection("desk");
                                          selectArticle(item.article_id);
                                        }}
                                        title={`Inspecter la dépêche #${item.article_id} dans le Desk`}
                                        className="text-left text-xs font-bold text-slate-100 hover:text-[#8abbff] hover:underline"
                                      >
                                        {displayTitle}
                                      </button>
                                    </div>

                                    <p className="text-[11px] text-slate-300 leading-snug">
                                      {item.justification}
                                    </p>
                                  </div>

                                  <div className="flex items-center gap-1.5 shrink-0">
                                    <button
                                      type="button"
                                      disabled={isBusy || isAccepted}
                                      onClick={() => void handleDecideTop10(item, "accept")}
                                      className="inline-flex items-center gap-1 rounded-[4px] bg-[#238551] px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-[#32a467] disabled:opacity-50 transition-colors"
                                    >
                                      {isBusy ? (
                                        <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                                      ) : (
                                        <Check className="h-3 w-3" aria-hidden="true" />
                                      )}
                                      <span>{isAccepted ? "Validée" : "Valider"}</span>
                                    </button>
                                    <button
                                      type="button"
                                      disabled={isBusy || isRejected}
                                      onClick={() => void handleDecideTop10(item, "reject")}
                                      className="inline-flex items-center gap-1 rounded-[4px] border border-[#cd4246]/50 bg-[#2e1618] px-2.5 py-1 text-[11px] font-semibold text-[#fa999c] hover:bg-[#451d20] disabled:opacity-50 transition-colors"
                                    >
                                      <XCircle className="h-3 w-3" aria-hidden="true" />
                                      <span>{isRejected ? "Rejetée" : "Rejeter"}</span>
                                    </button>
                                  </div>
                                </li>
                              );
                            })}
                          </ul>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </section>
          )}

          {/* Liste des dépêches de la revue (tiroir d'édition en colonne propre !) */}
          <div className="space-y-2.5">
            {items.length === 0 ? (
              <div className="rounded-xl border border-slate-800 bg-slate-900/40 p-10 text-center text-xs text-slate-400">
                Aucune dépêche étoilée (⭐). Retournez sur le Desk pour sélectionner vos faits saillants.
              </div>
            ) : (
              items.map((art, idx) => {
                const isEditing = editingId === art.id;
                return (
                  <div
                    key={art.id}
                    className={`rounded-xl border bg-slate-900/80 transition-colors flex flex-col ${
                      art.bulletin_included ? "border-slate-800" : "border-slate-800/50 opacity-60"
                    }`}
                  >
                    {/* Ligne principale */}
                    <div className="p-3.5 flex flex-wrap items-center justify-between gap-3">
                      <div className="flex items-start gap-3 flex-1 min-w-[260px]">
                        <input
                          type="checkbox"
                          aria-label={`Inclure ${art.display_title}`}
                          checked={art.bulletin_included === 1}
                          onChange={(e) =>
                            updateMetaMut.mutate({
                              id: art.id,
                              payload: { bulletin_included: e.target.checked ? 1 : 0 },
                            })
                          }
                          className="mt-1 h-4 w-4 accent-sky-500"
                        />
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-1.5 text-[11px] mb-1">
                            <span className="font-bold text-sky-300">{art.source_name}</span>
                            <span className="text-slate-500">•</span>
                            <span className="text-slate-400">{art.published_display}</span>
                            <span className={`rounded px-1.5 py-0.2 text-[10px] font-semibold ${art.has_fulltext ? "bg-emerald-500/20 text-emerald-300" : "bg-amber-500/20 text-amber-300"}`}>
                              {art.has_fulltext ? "Texte OK" : "Court"}
                            </span>
                            <span className={`rounded px-1.5 py-0.2 text-[10px] font-semibold ${art.is_translated ? "bg-emerald-500/20 text-emerald-300" : "bg-rose-500/20 text-rose-300"}`}>
                              {art.is_translated ? "VF OK" : "À traduire"}
                            </span>
                            <span className={`rounded px-1.5 py-0.2 text-[10px] font-semibold ${art.has_local_jpeg ? "bg-emerald-500/20 text-emerald-300" : "bg-slate-800 text-slate-400"}`}>
                              {art.has_local_jpeg ? "JPEG OK" : "Sans JPEG"}
                            </span>
                            {art.reliability_score && (
                              <span className="rounded bg-blue-900 px-1.5 py-0.2 text-[10px] font-bold text-blue-200">
                                {art.reliability_score}
                              </span>
                            )}
                            {chiefPinRequired && art.workflow_status === "validated" && (
                              <span className="inline-flex items-center gap-0.5 rounded bg-emerald-500/20 px-1.5 py-0.2 text-[10px] font-bold text-emerald-200">
                                <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                                Validé {art.validated_by ? `(${art.validated_by})` : ""}
                              </span>
                            )}
                            {chiefPinRequired && art.workflow_status === "proposed" && (
                              <span className="rounded bg-sky-500/20 px-1.5 py-0.2 text-[10px] font-bold text-sky-200">
                                Proposé {art.proposed_by ? `(${art.proposed_by})` : ""}
                              </span>
                            )}
                            {art.duplicate_warning && (
                              <span className="rounded bg-amber-500/25 px-1.5 py-0.2 text-[10px] font-bold text-amber-300">
                                ⚠ Doublon / Corroboration
                              </span>
                            )}
                          </div>
                          <p className="text-sm font-bold text-slate-100">{art.display_title}</p>
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-2 shrink-0">
                        <select
                          aria-label="Rubrique SDAT"
                          value={art.sdat_rubrique}
                          onChange={(e) =>
                            updateMetaMut.mutate({ id: art.id, payload: { sdat_rubrique: e.target.value } })
                          }
                          className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-200 max-w-[210px]"
                        >
                          {SDAT_RUBRIQUES.map((r) => (
                            <option key={r} value={r}>
                              {r}
                            </option>
                          ))}
                        </select>

                        <button
                          type="button"
                          onClick={() => moveItem(idx, -1)}
                          disabled={idx === 0}
                          aria-label="Monter la dépêche"
                          className="rounded-lg border border-slate-700 p-1.5 text-slate-300 hover:bg-slate-800 disabled:opacity-30"
                        >
                          <ArrowUp className="h-3.5 w-3.5" aria-hidden="true" />
                        </button>
                        <button
                          type="button"
                          onClick={() => moveItem(idx, 1)}
                          disabled={idx === items.length - 1}
                          aria-label="Descendre la dépêche"
                          className="rounded-lg border border-slate-700 p-1.5 text-slate-300 hover:bg-slate-800 disabled:opacity-30"
                        >
                          <ArrowDown className="h-3.5 w-3.5" aria-hidden="true" />
                        </button>
                        {chiefPinRequired && analystRole === "chief" && art.workflow_status !== "validated" && (
                          <button
                            type="button"
                            onClick={() => workflowMut.mutate({ id: art.id, status: "validated" })}
                            className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1 text-xs font-bold text-white hover:bg-emerald-500"
                          >
                            <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                            Valider
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => openEdit(art)}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs font-semibold text-slate-200 hover:bg-slate-700"
                        >
                          <Pencil className="h-3 w-3" aria-hidden="true" />
                          Éditer
                        </button>
                      </div>
                    </div>

                    {/* Tiroir d'édition en colonne propre SOUS la ligne */}
                    {isEditing && (
                      <div className="border-t border-slate-800 bg-slate-950/70 p-4 space-y-3 rounded-b-xl">
                        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                          <div className="md:col-span-2">
                            <label className="block text-[11px] font-semibold text-slate-300 mb-1">
                              Titre éditorial (surcharge bulletin)
                            </label>
                            <input
                              value={editDraft.bulletin_title_override}
                              onChange={(e) => setEditDraft({ ...editDraft, bulletin_title_override: e.target.value })}
                              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-100"
                            />
                          </div>
                          <div>
                            <label className="block text-[11px] font-semibold text-slate-300 mb-1">
                              Cotation OTAN (STANAG 2022)
                            </label>
                            <select
                              value={editDraft.reliability_score}
                              onChange={(e) => setEditDraft({ ...editDraft, reliability_score: e.target.value })}
                              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100"
                            >
                              {NATO_OPTIONS.map((o) => (
                                <option key={o.code} value={o.code}>
                                  {o.label}
                                </option>
                              ))}
                            </select>
                          </div>
                        </div>

                        <div>
                          <label className="block text-[11px] font-semibold text-slate-300 mb-1">
                            Corps de texte / Synthèse imprimée
                          </label>
                          <textarea
                            rows={4}
                            value={editDraft.bulletin_summary_override}
                            onChange={(e) => setEditDraft({ ...editDraft, bulletin_summary_override: e.target.value })}
                            className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-slate-100"
                          />
                        </div>

                        <div>
                          <label className="block text-[11px] font-semibold text-amber-300 mb-1">
                            Commentaire Analyste SDAT
                          </label>
                          <textarea
                            rows={2}
                            value={editDraft.analyst_note}
                            onChange={(e) => setEditDraft({ ...editDraft, analyst_note: e.target.value })}
                            className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-100"
                          />
                        </div>

                        <div className="flex justify-end gap-2">
                          <button
                            type="button"
                            onClick={() => setEditingId(null)}
                            className="rounded-lg border border-slate-700 px-3 py-1 text-xs font-semibold text-slate-300"
                          >
                            Fermer
                          </button>
                          <button
                            type="button"
                            onClick={() => updateMetaMut.mutate({ id: art.id, payload: editDraft })}
                            className="rounded-lg bg-sky-600 px-3.5 py-1 text-xs font-semibold text-white hover:bg-sky-500"
                          >
                            Enregistrer les modifications
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}

      {/* ONGLET 2 : ARCHIVES OFFICIELLES */}
      {tab === "archives" && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/75 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 bg-slate-950/60 text-slate-400">
              <tr>
                <th scope="col" className="px-4 py-3">Référence</th>
                <th scope="col" className="px-4 py-3">Édition</th>
                <th scope="col" className="px-4 py-3">Date</th>
                <th scope="col" className="px-4 py-3">Dépêches</th>
                <th scope="col" className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {archives.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-4 py-8 text-center text-slate-400">
                    Aucune édition archivée pour le moment.
                  </td>
                </tr>
              ) : (
                archives.map((arc) => (
                  <tr key={arc.id} className="hover:bg-slate-800/30">
                    <td className="px-4 py-3 font-mono font-bold text-sky-300">{arc.ref_code}</td>
                    <td className="px-4 py-3 font-semibold text-slate-100">{arc.edition}</td>
                    <td className="px-4 py-3 text-slate-300">{arc.edition_date}</td>
                    <td className="px-4 py-3 text-slate-300">{arc.articles_count}</td>
                    <td className="px-4 py-3 text-right space-x-2">
                      <a
                        href={`/api/bulletin/archives/${arc.id}/preview`}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-800 px-2.5 py-1 text-slate-200 hover:bg-slate-700"
                      >
                        <Printer className="h-3 w-3" aria-hidden="true" /> A4
                      </a>
                      <a
                        href={`/api/bulletin/archives/${arc.id}/docx`}
                        className="inline-flex items-center gap-1 rounded-md bg-teal-600 px-2.5 py-1 font-semibold text-white hover:bg-teal-500"
                      >
                        <FileDown className="h-3 w-3" aria-hidden="true" /> Word
                      </a>
                      <button
                        type="button"
                        onClick={() => setDeleteArchiveId(arc.id)}
                        aria-label={`Supprimer archive ${arc.ref_code}`}
                        className="inline-flex items-center rounded-md border border-rose-500/30 p-1.5 text-rose-400 hover:bg-rose-500/20"
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      )}

      {/* ONGLET 3 : COMPARATEUR D'ÉDITIONS V6 */}
      {tab === "compare" && (
        <div className="space-y-4">
          <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 flex flex-wrap items-end gap-4">
            <div className="flex-1 min-w-[220px]">
              <label htmlFor="cmp-left" className="block text-xs font-semibold text-slate-300 mb-1">
                Édition de référence (antérieure)
              </label>
              <select
                id="cmp-left"
                value={leftArchiveId}
                onChange={(e) => setLeftArchiveId(e.target.value ? Number(e.target.value) : "")}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
              >
                <option value="">Sélectionner une archive...</option>
                {archives.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.ref_code} — {a.edition} ({a.edition_date}, {a.articles_count} dépêches)
                  </option>
                ))}
              </select>
            </div>
            <div className="flex-1 min-w-[220px]">
              <label htmlFor="cmp-right" className="block text-xs font-semibold text-slate-300 mb-1">
                Édition comparée (récente)
              </label>
              <select
                id="cmp-right"
                value={rightArchiveId}
                onChange={(e) => setRightArchiveId(e.target.value ? Number(e.target.value) : "")}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
              >
                <option value="">Sélectionner une archive...</option>
                {archives.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.ref_code} — {a.edition} ({a.edition_date}, {a.articles_count} dépêches)
                  </option>
                ))}
              </select>
            </div>
          </div>

          {compareQuery.data && (
            <div className="space-y-4">
              {/* Deltas par rubrique */}
              <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-4">
                <h2 className="text-xs font-bold uppercase tracking-wider text-slate-300 mb-3">
                  Évolution volumétrique par rubrique SDAT
                </h2>
                <div className="grid grid-cols-1 sm:grid-cols-5 gap-2.5">
                  {compareQuery.data.rubrique_deltas.map((rd) => (
                    <div key={rd.rubrique} className="rounded-lg border border-slate-800 bg-slate-950 p-3">
                      <div className="text-[11px] font-semibold text-slate-300 truncate">{rd.short_label}</div>
                      <div className="mt-1 flex items-baseline justify-between">
                        <span className="text-xs text-slate-400">
                          {rd.left_count} → <strong className="text-white">{rd.right_count}</strong>
                        </span>
                        <span
                          className={`text-xs font-bold ${
                            rd.delta > 0 ? "text-rose-400" : rd.delta < 0 ? "text-emerald-400" : "text-slate-500"
                          }`}
                        >
                          {rd.delta > 0 ? `+${rd.delta}` : rd.delta}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
                <section className="rounded-xl border border-emerald-500/30 bg-emerald-950/15 p-4">
                  <h3 className="text-xs font-bold text-emerald-300 mb-2">
                    Nouveaux faits ({compareQuery.data.new_items.length})
                  </h3>
                  <ul className="space-y-2 text-xs">
                    {compareQuery.data.new_items.map((it, i) => (
                      <li key={i} className="text-slate-200">
                        <span className="text-emerald-400 font-bold">+ </span>
                        {it.title} <span className="text-slate-400">({it.source_name})</span>
                      </li>
                    ))}
                  </ul>
                </section>
                <section className="rounded-xl border border-amber-500/30 bg-amber-950/15 p-4">
                  <h3 className="text-xs font-bold text-amber-300 mb-2">
                    Dossiers persistants ({compareQuery.data.persistent_items.length})
                  </h3>
                  <ul className="space-y-2 text-xs">
                    {compareQuery.data.persistent_items.map((it, i) => (
                      <li key={i} className="text-slate-200">
                        <span className="text-amber-400 font-bold">↻ </span>
                        {it.title} <span className="text-slate-400">({it.source_name})</span>
                      </li>
                    ))}
                  </ul>
                </section>
                <section className="rounded-xl border border-slate-700 bg-slate-900/60 p-4">
                  <h3 className="text-xs font-bold text-slate-300 mb-2">
                    Clôturés / Sortis ({compareQuery.data.dropped_items.length})
                  </h3>
                  <ul className="space-y-2 text-xs">
                    {compareQuery.data.dropped_items.map((it, i) => (
                      <li key={i} className="text-slate-400">
                        <span>− </span>
                        {it.title} ({it.source_name})
                      </li>
                    ))}
                  </ul>
                </section>
              </div>
            </div>
          )}
        </div>
      )}

      {/* ONGLET 4 : JOURNAL D'AUDIT & TRAÇABILITÉ SDAT */}
      {tab === "audit" && (
        <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-extrabold text-white flex items-center gap-2">
                <History className="h-4 w-4 text-sky-400" aria-hidden="true" />
                Journal d&apos;Audit &amp; Traçabilité SDAT
              </h2>
              <p className="text-xs text-slate-400">
                Historique horodaté des cotations OTAN, sélections Revue SDAT, créations de dossiers et actions d&apos;administration.
              </p>
            </div>
            {chiefPinRequired && (
              <label className="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={validatedOnly}
                  onChange={(e) => setValidatedOnly(e.target.checked)}
                  className="accent-emerald-500"
                />
                Filtrer l&apos;Atelier sur dépêches validées uniquement
              </label>
            )}
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800 text-[11px] text-slate-400">
                <tr>
                  <th className="py-2 pr-3">Date (UTC)</th>
                  <th className="py-2 px-3">Opérateur</th>
                  <th className="py-2 px-3">Rôle</th>
                  <th className="py-2 px-3">Action</th>
                  <th className="py-2 pl-3">Détail</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {(auditQuery.data || []).map((log) => (
                  <tr key={log.id} className="text-slate-200">
                    <td className="py-2 pr-3 font-mono text-[11px] text-slate-400 whitespace-nowrap">
                      {log.created_at.slice(0, 19).replace("T", " ")}
                    </td>
                    <td className="py-2 px-3 font-semibold text-sky-300">{log.actor}</td>
                    <td className="py-2 px-3">
                      <span
                        className={`rounded px-1.5 py-0.5 text-[10px] font-bold uppercase ${
                          log.role === "chief" ? "bg-emerald-500/20 text-emerald-300" : "bg-slate-800 text-slate-300"
                        }`}
                      >
                        {log.role === "chief" ? (chiefPinRequired ? "Chef" : "Admin") : "Analyste"}
                      </span>
                    </td>
                    <td className="py-2 px-3 font-mono text-[11px]">{log.action} ({log.target_type} #{log.target_id})</td>
                    <td className="py-2 pl-3 text-slate-400 max-w-md truncate">{log.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Modale Clôture & Archivage */}
      <ModalDialog
        open={archiveModalOpen}
        onClose={() => setArchiveModalOpen(false)}
        title="Clôturer et Archiver l'Édition SDAT"
        subtitle="Fige un snapshot JSON immuable et génère le fichier Word (.docx) officiel."
        maxWidthClass="w-full max-w-md"
      >
        <div className="space-y-4">
          <p className="text-xs text-slate-300">
            Vous allez archiver l'édition <strong>{edition}</strong> contenant{" "}
            <strong>{items.filter((i) => i.bulletin_included === 1).length}</strong> dépêche(s) incluse(s).
          </p>
          <label className="flex items-start gap-2.5 text-xs text-slate-200 cursor-pointer">
            <input
              type="checkbox"
              checked={unstarAfter}
              onChange={(e) => setUnstarAfter(e.target.checked)}
              className="mt-0.5 h-4 w-4 accent-amber-500"
            />
            <span>
              Désétoiler uniquement les dépêches archivées après clôture (remet la file Revue au propre pour le quart suivant).
            </span>
          </label>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setArchiveModalOpen(false)}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-semibold text-slate-300"
            >
              Annuler
            </button>
            <button
              type="button"
              onClick={() => archiveMut.mutate()}
              disabled={archiveMut.isPending}
              className="rounded-lg bg-amber-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-amber-500"
            >
              Confirmer l'archivage
            </button>
          </div>
        </div>
      </ModalDialog>

      {/* Modale Confirmation Suppression Archive */}
      <ModalDialog
        open={deleteArchiveId !== null}
        onClose={() => setDeleteArchiveId(null)}
        title="Supprimer cette édition archivée ?"
        maxWidthClass="w-full max-w-sm"
      >
        <p className="text-xs text-slate-300 mb-4">
          Le snapshot JSON et le document Word archivé sur disque seront définitivement supprimés.
        </p>
        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={() => setDeleteArchiveId(null)}
            className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-semibold text-slate-300"
          >
            Annuler
          </button>
          <button
            type="button"
            onClick={() => deleteArchiveId !== null && deleteArchiveMut.mutate(deleteArchiveId)}
            className="rounded-lg bg-rose-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-rose-500"
          >
            Supprimer
          </button>
        </div>
      </ModalDialog>
    </main>
  );
}
