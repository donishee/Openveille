import { useEffect, useMemo, useRef, useState } from "react";
import {
  CheckCheck,
  Columns2,
  FileText,
  FilterX,
  Languages,
  LayoutGrid,
  Link2,
  List,
  Loader2,
  Sparkles,
  Star,
  X,
} from "lucide-react";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import type { ArticleSummary } from "../../types/api";
import { ENGINE_META, NATO_OPTIONS, formatRelativeTime, getProxiedImageUrl, sanitizeHexColor } from "../../utils/safe";

const ENGINE_KEYS = ["gdelt", "telegram", "facebook", "youtube", "audio_transcript", "web_feed", "monitor", "bing", "google", "yahoo", "direct", "rss_regional"];

export function FeedStream() {
  const filters = useDeskStore((s) => s.filters);
  const setFilter = useDeskStore((s) => s.setFilter);
  const patchFilters = useDeskStore((s) => s.patchFilters);
  const resetAllFilters = useDeskStore((s) => s.resetAllFilters);
  const layout = useDeskStore((s) => s.layout);
  const setLayout = useDeskStore((s) => s.setLayout);
  const density = useDeskStore((s) => s.density);
  const selectedArticleId = useDeskStore((s) => s.selectedArticleId);
  const selectArticle = useDeskStore((s) => s.selectArticle);
  const openEntityDossier = useDeskStore((s) => s.openEntityDossier);
  const autoTranslateEnabled = useDeskStore((s) => s.autoTranslateEnabled);
  const setAutoTranslateEnabled = useDeskStore((s) => s.setAutoTranslateEnabled);
  const showOriginalByArticle = useDeskStore((s) => s.showOriginalByArticle);
  const toggleArticleOriginal = useDeskStore((s) => s.toggleArticleOriginal);
  const setArticleOriginal = useDeskStore((s) => s.setArticleOriginal);
  const mediaProxyEnabled = useDeskStore((s) => s.mediaProxyEnabled);
  const pushToast = useDeskStore((s) => s.pushToast);

  const queryClient = useQueryClient();
  const attemptedAutoIdsRef = useRef<Set<number>>(new Set());
  const [translatingIds, setTranslatingIds] = useState<Set<number>>(new Set());

  const { data: stats } = useQuery({
    queryKey: ["stats"],
    queryFn: ({ signal }) => api.getStats(signal),
  });
  const { data: folders = [] } = useQuery({
    queryKey: ["folders"],
    queryFn: ({ signal }) => api.getFolders(signal),
  });
  const { data: tags = [] } = useQuery({
    queryKey: ["tags"],
    queryFn: ({ signal }) => api.getTags(signal),
  });

  const articlesQuery = useInfiniteQuery({
    queryKey: ["articles", filters],
    initialPageParam: 1,
    queryFn: ({ pageParam, signal }) =>
      api.getArticles(
        {
          period: filters.period,
          start_date: filters.startDate || undefined,
          end_date: filters.endDate || undefined,
          folder_id: filters.folderId,
          source_id: filters.sourceId,
          source: filters.source,
          keyword_id: filters.keywordId,
          tag_id: filters.tagId,
          engine: filters.engine,
          search: filters.search,
          bookmarked_only: filters.bookmarkedOnly,
          unread_only: filters.unreadOnly,
          reliability: filters.reliability || undefined,
          has_note: filters.hasNote ?? undefined,
          entity: filters.entity,
          corroborated_only: filters.corroboratedOnly,
          cluster_id: filters.clusterId,
          page: pageParam,
          limit: 48,
        },
        signal
      ),
    getNextPageParam: (lastPage) => (lastPage.page < lastPage.pages_count ? lastPage.page + 1 : undefined),
  });

  const articles: ArticleSummary[] = useMemo(
    () => articlesQuery.data?.pages.flatMap((p) => p.items) ?? [],
    [articlesQuery.data]
  );
  const totalCount = articlesQuery.data?.pages[0]?.total ?? 0;

  const pendingTranslateIds = useMemo(
    () =>
      articles
        .filter(
          (a) =>
            (!a.translation_status || a.translation_status === "none" || a.translation_status === "failed") &&
            !a.title_fr
        )
        .map((a) => a.id),
    [articles]
  );

  const batchTranslateMut = useMutation({
    mutationFn: (ids: number[]) => api.translateBatch(ids),
    onSuccess: (res) => {
      if (res.count > 0) {
        queryClient.invalidateQueries({ queryKey: ["articles"] });
      }
    },
  });

  // Auto-traduction transparente des aperçus (titre + chapô) visibles par lots de 12 (anti-429)
  useEffect(() => {
    if (!autoTranslateEnabled || batchTranslateMut.isPending) return;
    const toTranslate = pendingTranslateIds
      .filter((id) => !attemptedAutoIdsRef.current.has(id))
      .slice(0, 12);
    if (toTranslate.length === 0) return;

    toTranslate.forEach((id) => attemptedAutoIdsRef.current.add(id));
    batchTranslateMut.mutate(toTranslate);
  }, [autoTranslateEnabled, pendingTranslateIds, batchTranslateMut.isPending]);

  const singleTranslateMut = useMutation({
    mutationFn: (id: number) => api.translateArticle(id, true),
    onMutate: (id) => {
      setTranslatingIds((prev) => new Set(prev).add(id));
    },
    onSuccess: (res, id) => {
      setArticleOriginal(id, false);
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      queryClient.invalidateQueries({ queryKey: ["article", id] });
      if (res.status === "french_native") {
        pushToast("Dépêche déjà en français natif.", "info");
      } else if (res.status === "failed") {
        pushToast("Traduction temporairement indisponible pour cette dépêche.", "warning");
      } else {
        pushToast("Dépêche traduite en français (VF).", "success");
      }
    },
    onError: (e: Error) => pushToast(e.message, "error"),
    onSettled: (_d, _e, id) => {
      setTranslatingIds((prev) => {
        const next = new Set(prev);
        next.delete(id);
        return next;
      });
    },
  });

  const handleManualTranslateVisible = () => {
    const ids = pendingTranslateIds.slice(0, 30);
    if (ids.length === 0) {
      pushToast("Toutes les dépêches affichées sont déjà en français.", "info");
      return;
    }
    ids.forEach((id) => attemptedAutoIdsRef.current.add(id));
    batchTranslateMut.mutate(ids, {
      onSuccess: (res) => {
        queryClient.invalidateQueries({ queryKey: ["articles"] });
        pushToast(`${res.count} dépêche(s) traitée(s) en français.`, "success");
      },
      onError: (e: Error) => pushToast(e.message, "error"),
    });
  };

  const bookmarkMut = useMutation({
    mutationFn: (id: number) => api.toggleBookmark(id),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      queryClient.invalidateQueries({ queryKey: ["stats"] });
      queryClient.invalidateQueries({ queryKey: ["bulletin"] });
      pushToast(res.message, res.is_bookmarked ? "success" : "info");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const markAllReadMut = useMutation({
    mutationFn: () =>
      api.markAllRead({
        folder_id: filters.folderId,
        source_id: filters.sourceId,
        keyword_id: filters.keywordId,
      }),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      queryClient.invalidateQueries({ queryKey: ["stats"] });
      queryClient.invalidateQueries({ queryKey: ["folders"] });
      pushToast(res.message, "success");
    },
  });

  // Titre contextuel dynamique
  const feedTitle = useMemo(() => {
    if (filters.bookmarkedOnly) return "Sélection Revue de Presse SDAT";
    if (filters.source) return `Source : ${filters.source}`;
    if (filters.entity) return `Entité : ${filters.entity}`;
    if (filters.folderId !== null) {
      return folders.find((f) => f.id === filters.folderId)?.name || "Théâtre";
    }
    if (filters.tagId !== null) {
      return `#${tags.find((t) => t.id === filters.tagId)?.name || "Tag"}`;
    }
    if (filters.corroboratedOnly) return "Sujets corroborés (≥ 2 sources)";
    if (filters.unreadOnly) return "Dépêches non lues";
    return "Tous les flux géopolitiques";
  }, [filters, folders, tags]);

  // Pastilles de filtres actifs (inclut `state.source` pour ne jamais bloquer l'utilisateur !)
  const activePills: Array<{ label: string; onClear: () => void }> = [];
  if (filters.source) activePills.push({ label: `Source : ${filters.source}`, onClear: () => setFilter("source", null) });
  if (filters.engine) {
    activePills.push({
      label: `Moteur : ${ENGINE_META[filters.engine]?.short || filters.engine}`,
      onClear: () => setFilter("engine", null),
    });
  }
  if (filters.reliability) {
    activePills.push({ label: `OTAN : ${filters.reliability}`, onClear: () => setFilter("reliability", "") });
  }
  if (filters.hasNote) activePills.push({ label: "Annotées SDAT", onClear: () => setFilter("hasNote", null) });
  if (filters.entity) activePills.push({ label: `Cible : ${filters.entity}`, onClear: () => setFilter("entity", null) });
  if (filters.clusterId) activePills.push({ label: "Cluster actif", onClear: () => setFilter("clusterId", null) });
  if (filters.search) activePills.push({ label: `Recherche : "${filters.search}"`, onClear: () => setFilter("search", "") });

  const isCompact = density === "compact";
  const gridClass =
    layout === "list"
      ? `flex flex-col ${isCompact ? "gap-1.5" : "gap-2"}`
      : layout === "magazine"
        ? `grid grid-cols-1 lg:grid-cols-2 ${isCompact ? "gap-2.5" : "gap-3.5"}`
        : selectedArticleId
          ? `grid grid-cols-1 xl:grid-cols-2 ${isCompact ? "gap-2.5" : "gap-3"}`
          : `grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 ${isCompact ? "gap-2.5" : "gap-3.5"}`;

  return (
    <main className="flex-1 min-w-0 flex flex-col overflow-hidden bg-transparent">
      {/* Bandeau synthétique KPI tactique (cliquable pour filtrage rapide) */}
      <div className="hidden sm:grid grid-cols-4 gap-2 border-b border-slate-800/80 bg-[#080f1f]/90 px-4 py-2">
        <button
          type="button"
          onClick={() => {
            resetAllFilters(false);
            patchFilters({ period: "24h" });
          }}
          className="rounded-lg border border-slate-800/90 bg-[#0d1629] px-3 py-1.5 text-left hover:border-sky-500/40 transition-colors"
        >
          <div className="text-[9.5px] font-extrabold uppercase tracking-[0.1em] text-slate-400">Flux 24 heures</div>
          <div className="mt-0.5 flex items-baseline justify-between">
            <span className="ov-tabular text-sm font-extrabold text-white">{stats?.articles_24h ?? 0}</span>
            <span className="text-[10px] text-sky-400 font-semibold">dépêches</span>
          </div>
        </button>

        <button
          type="button"
          onClick={() => {
            resetAllFilters(true);
            patchFilters({ unreadOnly: true });
          }}
          className={`rounded-lg border px-3 py-1.5 text-left transition-colors ${
            filters.unreadOnly
              ? "border-sky-500/60 bg-sky-950/35"
              : "border-slate-800/90 bg-[#0d1629] hover:border-sky-500/40"
          }`}
        >
          <div className="text-[9.5px] font-extrabold uppercase tracking-[0.1em] text-slate-400">À traiter (Non lus)</div>
          <div className="mt-0.5 flex items-baseline justify-between">
            <span className="ov-tabular text-sm font-extrabold text-sky-200">{stats?.unread_count ?? 0}</span>
            <span className="text-[10px] text-slate-400">triage</span>
          </div>
        </button>

        <button
          type="button"
          onClick={() => {
            resetAllFilters(true);
            patchFilters({ corroboratedOnly: true });
          }}
          className={`rounded-lg border px-3 py-1.5 text-left transition-colors ${
            filters.corroboratedOnly
              ? "border-emerald-500/60 bg-emerald-950/35"
              : "border-slate-800/90 bg-[#0d1629] hover:border-emerald-500/40"
          }`}
        >
          <div className="text-[9.5px] font-extrabold uppercase tracking-[0.1em] text-slate-400">Corroborés ≥ 2 src</div>
          <div className="mt-0.5 flex items-baseline justify-between">
            <span className="ov-tabular text-sm font-extrabold text-emerald-300">Recoupés</span>
            <span className="text-[10px] text-emerald-400/90 font-semibold">fiabilité</span>
          </div>
        </button>

        <button
          type="button"
          onClick={() => {
            resetAllFilters(false);
            patchFilters({ bookmarkedOnly: true, period: "all" });
          }}
          className={`rounded-lg border px-3 py-1.5 text-left transition-colors ${
            filters.bookmarkedOnly
              ? "border-amber-500/60 bg-amber-950/35"
              : "border-slate-800/90 bg-[#0d1629] hover:border-amber-500/40"
          }`}
        >
          <div className="text-[9.5px] font-extrabold uppercase tracking-[0.1em] text-slate-400">Sélection Revue SDAT</div>
          <div className="mt-0.5 flex items-baseline justify-between">
            <span className="ov-tabular text-sm font-extrabold text-amber-300">{stats?.bookmarked_count ?? 0}</span>
            <span className="text-[10px] text-amber-400/90 font-semibold">retenues ⭐</span>
          </div>
        </button>
      </div>

      {/* Barre d'état & outils de triage */}
      <div className="border-b border-slate-800/80 bg-[#09101f]/80 px-4 py-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2.5 min-w-0">
          <h1 className="text-sm font-extrabold tracking-tight text-slate-100 truncate">{feedTitle}</h1>
          <span className="ov-tabular rounded-full border border-slate-700/80 bg-[#0d1629] px-2 py-0.5 text-[11px] font-bold text-slate-200 shrink-0">
            {totalCount} dépêche{totalCount > 1 ? "s" : ""}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor="nato-filter-select" className="sr-only">
            Filtrer par cotation OTAN
          </label>
          <select
            id="nato-filter-select"
            value={filters.reliability}
            onChange={(e) => setFilter("reliability", e.target.value)}
            className="rounded-lg border border-slate-800 bg-slate-900 px-2 py-1 text-xs text-slate-200"
          >
            <option value="">OTAN : Tous</option>
            <option value="graded">Toutes dépêches cotées</option>
            {NATO_OPTIONS.filter((o) => o.code).map((o) => (
              <option key={o.code} value={o.code}>
                {o.code}
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => setAutoTranslateEnabled(!autoTranslateEnabled)}
            aria-pressed={autoTranslateEnabled}
            title={
              autoTranslateEnabled
                ? "Traduction automatique en français activée (cliquer pour désactiver)"
                : "Traduction automatique désactivée (cliquer pour réactiver)"
            }
            className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-xs font-semibold transition-colors ${
              autoTranslateEnabled
                ? "border-sky-500/40 bg-sky-500/15 text-sky-200"
                : "border-slate-800 bg-slate-900 text-slate-400 hover:text-white"
            }`}
          >
            {batchTranslateMut.isPending ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin text-sky-300" aria-hidden="true" />
            ) : (
              <Languages className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            <span>Auto-FR</span>
          </button>

          {pendingTranslateIds.length > 0 && (
            <button
              type="button"
              onClick={handleManualTranslateVisible}
              disabled={batchTranslateMut.isPending}
              title="Traduire immédiatement les dépêches visibles en français"
              className="inline-flex items-center gap-1 rounded-lg border border-sky-600/60 bg-sky-600/25 px-2 py-1 text-xs font-semibold text-sky-100 hover:bg-sky-600/40 disabled:opacity-60 transition-colors"
            >
              <Languages className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Traduire ({pendingTranslateIds.length})</span>
            </button>
          )}

          <button
            type="button"
            onClick={() => setFilter("hasNote", filters.hasNote ? null : true)}
            aria-pressed={Boolean(filters.hasNote)}
            className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-xs font-medium transition-colors ${
              filters.hasNote
                ? "border-amber-500/50 bg-amber-500/20 text-amber-200"
                : "border-slate-800 bg-slate-900 text-slate-300 hover:text-white"
            }`}
          >
            <FileText className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Annotées</span>
          </button>

          {/* Vues */}
          <div role="group" aria-label="Mode d'affichage" className="flex items-center rounded-lg border border-slate-800 bg-slate-900 p-0.5">
            <button
              type="button"
              onClick={() => setLayout("cards")}
              aria-label="Vue Grille 3 colonnes"
              aria-pressed={layout === "cards"}
              className={`rounded p-1.5 ${layout === "cards" ? "bg-sky-600 text-white" : "text-slate-400 hover:text-white"}`}
            >
              <LayoutGrid className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={() => setLayout("magazine")}
              aria-label="Vue Magazine 2 colonnes"
              aria-pressed={layout === "magazine"}
              className={`rounded p-1.5 ${layout === "magazine" ? "bg-sky-600 text-white" : "text-slate-400 hover:text-white"}`}
            >
              <Columns2 className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={() => setLayout("list")}
              aria-label="Vue Liste compacte"
              aria-pressed={layout === "list"}
              className={`rounded p-1.5 ${layout === "list" ? "bg-sky-600 text-white" : "text-slate-400 hover:text-white"}`}
            >
              <List className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>

          <button
            type="button"
            onClick={() => markAllReadMut.mutate()}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1 text-xs font-medium text-slate-300 hover:bg-slate-800 hover:text-white"
          >
            <CheckCheck className="h-3.5 w-3.5" aria-hidden="true" />
            <span className="hidden sm:inline">Tout lu</span>
          </button>
        </div>
      </div>

      {/* Ruban Moteurs OSINT (avec fondu de défilement Modern Web Guidance) */}
      <div className="ov-scroll-fade-x border-b border-slate-800/60 bg-[#070d1b]/70 px-4 py-1.5 flex items-center gap-1.5 overflow-x-auto">
        <button
          type="button"
          onClick={() => setFilter("engine", null)}
          className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold transition-colors whitespace-nowrap ${
            filters.engine === null
              ? "bg-sky-600 text-white shadow-sm"
              : "bg-[#0d1629] text-slate-300 hover:bg-slate-800 border border-slate-800"
          }`}
        >
          Tous moteurs
        </button>
        {ENGINE_KEYS.map((eng) => {
          const meta = ENGINE_META[eng];
          const cnt = stats?.by_engine?.[eng] ?? 0;
          const active = filters.engine === eng;
          return (
            <button
              key={eng}
              type="button"
              onClick={() => setFilter("engine", active ? null : eng)}
              className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium transition-colors whitespace-nowrap ${
                active
                  ? "bg-sky-500/25 text-sky-200 border border-sky-500/50"
                  : "bg-[#0d1629]/90 text-slate-300 hover:bg-slate-800 border border-slate-800"
              }`}
            >
              <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: meta.color }} />
              <span>{meta.short}</span>
              <span className="ov-tabular text-[10px] text-slate-400">{cnt}</span>
            </button>
          );
        })}
      </div>

      {/* Pastilles de filtres actifs (toujours nettoyables) */}
      {activePills.length > 0 && (
        <div className="border-b border-slate-800/60 bg-slate-900/50 px-4 py-1.5 flex flex-wrap items-center gap-1.5">
          {activePills.map((pill) => (
            <span
              key={pill.label}
              className="inline-flex items-center gap-1 rounded-full border border-sky-500/30 bg-sky-500/15 px-2.5 py-0.5 text-[11px] font-medium text-sky-200"
            >
              {pill.label}
              <button
                type="button"
                onClick={pill.onClear}
                aria-label={`Retirer le filtre ${pill.label}`}
                className="hover:text-white"
              >
                <X className="h-3 w-3" aria-hidden="true" />
              </button>
            </span>
          ))}
          <button
            type="button"
            onClick={() => resetAllFilters(false)}
            className="inline-flex items-center gap-1 text-[11px] font-semibold text-rose-300 hover:text-rose-200 ml-1"
          >
            <FilterX className="h-3 w-3" aria-hidden="true" />
            Réinitialiser
          </button>
        </div>
      )}

      {/* Flux scrollable */}
      <div className="flex-1 overflow-y-auto p-4">
        {articlesQuery.isLoading ? (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3.5">
            {Array.from({ length: 6 }).map((_, idx) => (
              <div key={idx} className="h-56 rounded-xl border border-slate-800 bg-slate-900/50 animate-pulse" />
            ))}
          </div>
        ) : articlesQuery.isError ? (
          <div className="rounded-xl border border-rose-500/40 bg-rose-950/30 p-6 text-center">
            <p className="text-sm font-semibold text-rose-200">
              Erreur de chargement : {(articlesQuery.error as Error).message}
            </p>
            <button
              type="button"
              onClick={() => articlesQuery.refetch()}
              className="mt-3 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white"
            >
              Réessayer
            </button>
          </div>
        ) : articles.length === 0 ? (
          <div className="rounded-xl border border-slate-800 bg-slate-900/40 p-10 text-center">
            <p className="text-sm font-semibold text-slate-200">Aucune dépêche pour ces critères.</p>
            <p className="text-xs text-slate-400 mt-1">
              Élargissez la fenêtre temporelle (ex: 7j / Tout), réinitialisez les filtres ou lancez une synchronisation.
            </p>
            <button
              type="button"
              onClick={() => resetAllFilters(false)}
              className="mt-4 rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-sky-500"
            >
              Réinitialiser les filtres
            </button>
          </div>
        ) : (
          <>
            <div className={gridClass}>
              {articles.map((art, artIdx) => {
                const isSelected = selectedArticleId === art.id;
                const isNativeFr = art.translation_status === "french_native";
                const hasTranslation =
                  Boolean(art.title_fr) &&
                  (art.translation_status === "completed" || art.translation_status === "title_only");
                const showOrig = Boolean(showOriginalByArticle[art.id]);
                const showingFrench = hasTranslation && !showOrig;
                const title = showingFrench ? art.title_fr || art.title : art.title;
                const excerpt = showingFrench ? art.content_fr || art.summary : art.summary || art.content_fr;
                const isTranslatingThis = translatingIds.has(art.id);
                const engMeta = ENGINE_META[art.engine] || ENGINE_META.google;
                const imgSrc = getProxiedImageUrl(art.image_url, art.local_image_path, mediaProxyEnabled);
                const isPriorityTag = art.tags.some((t) => t.name.toLowerCase().includes("priorit"));
                const leftRailClass = isSelected
                  ? "border-l-[3px] border-l-sky-400"
                  : art.is_bookmarked
                    ? "border-l-[3px] border-l-amber-400"
                    : isPriorityTag
                      ? "border-l-[3px] border-l-rose-500"
                      : art.corroboration_count > 0
                        ? "border-l-[3px] border-l-emerald-500"
                        : "border-l-[3px] border-l-slate-700/60";
                const natoTierClass = art.reliability_score?.startsWith("A") || art.reliability_score?.startsWith("B")
                  ? "bg-emerald-950/90 border-emerald-500/45 text-emerald-200"
                  : art.reliability_score?.startsWith("E") || art.reliability_score?.startsWith("F")
                    ? "bg-rose-950/90 border-rose-500/45 text-rose-200"
                    : "bg-blue-950/90 border-blue-500/45 text-blue-200";
                const deferCardClass = artIdx >= 6 ? "ov-feed-card-deferred" : "";
                const deferRowClass = artIdx >= 10 ? "ov-feed-row-deferred" : "";

                const renderTranslateBtn = (compact = false) => {
                  if (isNativeFr) {
                    return (
                      <span
                        title="Dépêche rédigée nativement en français"
                        className="rounded px-1.5 py-0.5 text-[10px] font-semibold text-slate-400 bg-slate-800/70"
                      >
                        FR
                      </span>
                    );
                  }
                  if (hasTranslation) {
                    return (
                      <button
                        type="button"
                        onClick={() => toggleArticleOriginal(art.id)}
                        title={
                          showOrig
                            ? "Revenir à la traduction française (VF)"
                            : "Afficher dans la langue originale (VO)"
                        }
                        className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-semibold transition-colors ${
                          showOrig
                            ? "bg-sky-500/20 text-sky-200 border border-sky-500/40 hover:bg-sky-500/30"
                            : "bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 hover:bg-emerald-500/25"
                        }`}
                      >
                        <Languages className="h-3 w-3 shrink-0" aria-hidden="true" />
                        <span>{compact ? (showOrig ? "VF" : "VO") : showOrig ? "Voir VF" : "Traduit FR • VO"}</span>
                      </button>
                    );
                  }
                  return (
                    <button
                      type="button"
                      onClick={() => singleTranslateMut.mutate(art.id)}
                      disabled={isTranslatingThis}
                      title="Traduire cette dépêche en français"
                      className="inline-flex items-center gap-1 rounded-md border border-sky-500/35 bg-sky-500/10 px-2 py-0.5 text-[11px] font-semibold text-sky-300 hover:bg-sky-500/25 disabled:opacity-60 transition-colors"
                    >
                      {isTranslatingThis ? (
                        <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                      ) : (
                        <Languages className="h-3 w-3 shrink-0" aria-hidden="true" />
                      )}
                      <span>{isTranslatingThis ? "Trad..." : compact ? "Traduire" : "Traduire FR"}</span>
                    </button>
                  );
                };

                if (layout === "list") {
                  return (
                    <article
                      key={art.id}
                      className={`group rounded-xl border ${leftRailClass} ${deferRowClass} ${
                        isCompact ? "px-3 py-1.5" : "px-3.5 py-2.5"
                      } transition-colors flex items-center justify-between gap-3 ${
                        isSelected
                          ? "border-sky-500 bg-sky-950/35"
                          : art.is_read
                            ? "border-slate-800/70 bg-[#0c1426]/65 opacity-80 hover:opacity-100"
                            : "ov-card"
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => selectArticle(art.id)}
                        className="flex-1 min-w-0 text-left"
                      >
                        <div className="flex items-center gap-2 text-[11px] text-slate-400 mb-0.5">
                          <span className="font-semibold text-slate-300 truncate max-w-[160px]">{art.source_name}</span>
                          <span>•</span>
                          <span>{formatRelativeTime(art.published_at)}</span>
                          <span
                            className="rounded px-1.5 py-0.2 text-[10px] font-semibold text-white"
                            style={{ backgroundColor: engMeta.color }}
                          >
                            {engMeta.short}
                          </span>
                          {art.reliability_score && (
                            <span className="rounded bg-blue-900/80 px-1.5 py-0.2 text-[10px] font-bold text-blue-200">
                              {art.reliability_score}
                            </span>
                          )}
                          {art.corroboration_count > 0 && (
                            <span className="inline-flex items-center gap-0.5 rounded bg-emerald-500/20 px-1.5 py-0.2 text-[10px] font-semibold text-emerald-300">
                              <Link2 className="h-2.5 w-2.5" aria-hidden="true" />+{art.corroboration_count}
                            </span>
                          )}
                          {art.image_recycled_flag && (
                            <span
                              title="Image potentiellement recyclée (dHash >= 7 jours)"
                              className="inline-flex items-center gap-0.5 rounded bg-amber-500/20 border border-amber-500/40 px-1.5 py-0.2 text-[10px] font-bold text-amber-300"
                            >
                              ⚠ Photo recyclée
                            </span>
                          )}
                        </div>
                        <p className={`text-xs truncate ${art.is_read ? "font-normal text-slate-300" : "font-semibold text-slate-100"}`}>
                          {title}
                        </p>
                      </button>

                      <div className="flex items-center gap-1.5 shrink-0">
                        {renderTranslateBtn(true)}
                        <button
                          type="button"
                          onClick={() => bookmarkMut.mutate(art.id)}
                          aria-label={art.is_bookmarked ? "Retirer de la Revue SDAT" : "Retenir pour la Revue SDAT"}
                          aria-pressed={art.is_bookmarked}
                          className={`p-1.5 rounded-lg transition-colors ${
                            art.is_bookmarked ? "text-amber-400 bg-amber-500/15" : "text-slate-400 hover:text-amber-300"
                          }`}
                        >
                          <Star className={`h-4 w-4 ${art.is_bookmarked ? "fill-amber-400" : ""}`} aria-hidden="true" />
                        </button>
                      </div>
                    </article>
                  );
                }

                return (
                  <article
                    key={art.id}
                    className={`rounded-xl border ${leftRailClass} ${deferCardClass} overflow-hidden flex flex-col transition-all ${
                      isSelected
                        ? "border-sky-500 ring-1 ring-sky-500/45 bg-[#12203b]"
                        : art.is_read
                          ? "border-slate-800/70 bg-[#0b1324]/70 opacity-85 hover:opacity-100"
                          : "ov-card"
                    }`}
                  >
                    {imgSrc && (
                      <button
                        type="button"
                        onClick={() => selectArticle(art.id)}
                        className={`relative block w-full ${isCompact ? "h-28" : "h-36"} bg-[#050914] overflow-hidden`}
                      >
                        <img
                          src={imgSrc}
                          alt=""
                          loading="lazy"
                          onError={(e) => {
                            (e.currentTarget.parentElement as HTMLElement).style.display = "none";
                          }}
                          className="h-full w-full object-cover transition-transform duration-300 hover:scale-[1.03]"
                        />
                        <span
                          className="absolute left-2.5 top-2 rounded-md px-2 py-0.5 text-[10px] font-bold text-white shadow"
                          style={{ backgroundColor: engMeta.color }}
                        >
                          {engMeta.short}
                        </span>
                        {art.corroboration_count > 0 && (
                          <span className="absolute right-2.5 top-2 inline-flex items-center gap-1 rounded-md bg-emerald-950/90 border border-emerald-500/40 px-2 py-0.5 text-[10px] font-bold text-emerald-300">
                            <Link2 className="h-3 w-3" aria-hidden="true" />
                            {art.corroboration_count + 1} sources
                          </span>
                        )}
                        {art.image_recycled_flag && (
                          <span
                            title="Image potentiellement recyclée (dHash >= 7 jours)"
                            className="absolute left-2.5 bottom-2 inline-flex items-center gap-1 rounded-md bg-amber-950/95 border border-amber-500/60 px-2 py-0.5 text-[10px] font-bold text-amber-200 shadow"
                          >
                            ⚠ Image recyclée
                          </span>
                        )}
                      </button>
                    )}

                    <div className={`${isCompact ? "p-2.5 gap-1.5" : "p-3.5 gap-2"} flex flex-col flex-1`}>
                      <div className="flex items-center justify-between gap-2 text-[11px] text-slate-400">
                        <button
                          type="button"
                          onClick={() => setFilter("source", art.source_name)}
                          title="Filtrer par cette source"
                          className="font-semibold text-sky-300/90 hover:text-sky-200 hover:underline truncate text-left"
                        >
                          {art.source_name}
                        </button>
                        <span className="ov-tabular shrink-0">{formatRelativeTime(art.published_at)}</span>
                      </div>

                      <button
                        type="button"
                        onClick={() => selectArticle(art.id)}
                        className="text-left group"
                      >
                        <h2
                          className={`${isCompact ? "text-[13px]" : "text-sm"} leading-snug line-clamp-3 group-hover:text-sky-300 transition-colors ${
                            art.is_read ? "font-medium text-slate-300" : "font-bold text-slate-100"
                          }`}
                        >
                          {title}
                        </h2>
                      </button>

                      {excerpt && !isCompact && (
                        <p className="text-xs text-slate-400 line-clamp-2 leading-relaxed">
                          {excerpt.slice(0, 180)}
                        </p>
                      )}

                      {/* Tags + Entités + OTAN + IA */}
                      <div className="mt-auto pt-2 flex flex-wrap items-center gap-1.5">
                        {art.reliability_score && (
                          <span className={`ov-mono rounded border px-1.5 py-0.5 text-[10px] font-bold ${natoTierClass}`}>
                            OTAN {art.reliability_score}
                          </span>
                        )}
                        {art.ai_summary && (
                          <span className="inline-flex items-center gap-0.5 rounded bg-violet-500/20 border border-violet-500/40 px-1.5 py-0.5 text-[10px] font-semibold text-violet-200">
                            <Sparkles className="h-2.5 w-2.5" aria-hidden="true" />
                            IA
                          </span>
                        )}
                        {(art.ioc_count ?? 0) > 0 && (
                          <span className="rounded bg-cyan-500/20 border border-cyan-500/40 px-1.5 py-0.5 font-mono text-[10px] font-bold text-cyan-200">
                            IOC ({art.ioc_count})
                          </span>
                        )}
                        {art.tags.slice(0, 2).map((tg) => (
                          <span
                            key={tg.id}
                            className="rounded-full px-2 py-0.5 text-[10px] font-semibold text-white"
                            style={{ backgroundColor: sanitizeHexColor(tg.color) }}
                          >
                            #{tg.name}
                          </span>
                        ))}
                        {art.entities.slice(0, 2).map((ent) => (
                          <button
                            key={ent.name}
                            type="button"
                            onClick={() => openEntityDossier(ent.name)}
                            className="rounded-full border border-slate-700 bg-slate-800/80 px-2 py-0.5 text-[10px] font-medium text-slate-200 hover:border-sky-500 hover:text-sky-200"
                          >
                            {ent.name}
                          </button>
                        ))}
                      </div>

                      <div className="border-t border-slate-800/70 pt-2 flex items-center justify-between gap-2 text-[11px] text-slate-400">
                        <span className="truncate">{art.keyword_term || "Veille"} • {art.reading_time_min} min</span>
                        <div className="flex items-center gap-1.5 shrink-0">
                          {renderTranslateBtn(false)}
                          <button
                            type="button"
                            onClick={() => bookmarkMut.mutate(art.id)}
                            aria-label={art.is_bookmarked ? "Retirer de la Revue SDAT" : "Retenir pour la Revue SDAT"}
                            aria-pressed={art.is_bookmarked}
                            className={`inline-flex items-center gap-1 rounded-md px-2 py-1 font-semibold transition-colors ${
                              art.is_bookmarked
                                ? "bg-amber-500/20 text-amber-300"
                                : "text-slate-400 hover:bg-slate-800 hover:text-amber-300"
                            }`}
                          >
                            <Star className={`h-3.5 w-3.5 ${art.is_bookmarked ? "fill-amber-400" : ""}`} aria-hidden="true" />
                            <span>{art.is_bookmarked ? "Retenu" : "Revue"}</span>
                          </button>
                        </div>
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>

            {articlesQuery.hasNextPage && (
              <div className="mt-6 flex justify-center">
                <button
                  type="button"
                  onClick={() => articlesQuery.fetchNextPage()}
                  disabled={articlesQuery.isFetchingNextPage}
                  className="rounded-xl border border-slate-700 bg-slate-900 px-5 py-2 text-xs font-semibold text-slate-200 hover:bg-slate-800 disabled:opacity-60"
                >
                  {articlesQuery.isFetchingNextPage ? "Chargement..." : "Charger plus de dépêches (+48)"}
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </main>
  );
}
