import { useState } from "react";
import {
  AlertTriangle,
  Bookmark,
  ChevronDown,
  ChevronRight,
  Folder,
  Globe,
  Inbox,
  Layers,
  Link2,
  Plus,
  Radio,
  Sparkles,
  Tag,
  Trash2,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import { sanitizeHexColor } from "../../utils/safe";
import { ModalDialog } from "../ui/ModalDialog";

export function Sidebar() {
  const sidebarOpen = useDeskStore((s) => s.sidebarOpen);
  const filters = useDeskStore((s) => s.filters);
  const patchFilters = useDeskStore((s) => s.patchFilters);
  const resetAllFilters = useDeskStore((s) => s.resetAllFilters);
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const expandedFolders = useDeskStore((s) => s.expandedFolders);
  const toggleFolderExpanded = useDeskStore((s) => s.toggleFolderExpanded);
  const pushToast = useDeskStore((s) => s.pushToast);

  const queryClient = useQueryClient();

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
  const { data: savedViews = [] } = useQuery({
    queryKey: ["saved-views"],
    queryFn: ({ signal }) => api.getSavedViews(signal),
  });

  // Modales natives <dialog> (zéro window.prompt / window.confirm)
  const [newTheaterOpen, setNewTheaterOpen] = useState(false);
  const [theaterName, setTheaterName] = useState("");
  const [theaterKeywords, setTheaterKeywords] = useState("");
  const [theaterUrl, setTheaterUrl] = useState("");

  const [newTagOpen, setNewTagOpen] = useState(false);
  const [tagName, setTagName] = useState("");
  const [tagColor, setTagColor] = useState("#ef4444");

  const [newViewOpen, setNewViewOpen] = useState(false);
  const [viewName, setViewName] = useState("");
  const [viewIcon, setViewIcon] = useState("🔖");

  const createFolderMut = useMutation({
    mutationFn: () =>
      api.createFolder({
        name: theaterName.trim(),
        keywords: theaterKeywords
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        source_url: theaterUrl.trim() || undefined,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["folders"] });
      queryClient.invalidateQueries({ queryKey: ["sources"] });
      pushToast(`Théâtre « ${theaterName} » créé.`, "success");
      setTheaterName("");
      setTheaterKeywords("");
      setTheaterUrl("");
      setNewTheaterOpen(false);
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const createTagMut = useMutation({
    mutationFn: () => api.createTag({ name: tagName.trim(), color: tagColor }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["tags"] });
      pushToast(`Tag #${tagName} créé.`, "success");
      setTagName("");
      setNewTagOpen(false);
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const createViewMut = useMutation({
    mutationFn: () =>
      api.createSavedView({
        name: viewName.trim(),
        icon: viewIcon.trim() || "🔖",
        filters_json: JSON.stringify({
          period: filters.period,
          folder_id: filters.folderId,
          tag_id: filters.tagId,
          engine: filters.engine,
          search: filters.search,
          unread_only: filters.unreadOnly,
          bookmarked_only: filters.bookmarkedOnly,
          corroborated_only: filters.corroboratedOnly,
          reliability: filters.reliability,
        }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["saved-views"] });
      pushToast(`Vue « ${viewName} » enregistrée.`, "success");
      setViewName("");
      setNewViewOpen(false);
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const deleteViewMut = useMutation({
    mutationFn: (id: number) => api.deleteSavedView(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["saved-views"] });
      pushToast("Vue supprimée.", "info");
    },
  });

  const applySavedView = (filtersJson: string) => {
    try {
      const f = JSON.parse(filtersJson || "{}");
      resetAllFilters(false);
      patchFilters({
        period: f.period || "48h",
        folderId: f.folder_id ?? null,
        tagId: f.tag_id ?? null,
        engine: f.engine ?? null,
        search: f.search || "",
        unreadOnly: Boolean(f.unread_only),
        bookmarkedOnly: Boolean(f.bookmarked_only),
        corroboratedOnly: Boolean(f.corroborated_only),
        reliability: f.reliability || "",
      });
    } catch {
      pushToast("Configuration de vue invalide.", "warning");
    }
  };

  if (!sidebarOpen) return null;

  const isAllActive =
    !filters.unreadOnly &&
    !filters.bookmarkedOnly &&
    !filters.corroboratedOnly &&
    filters.folderId === null &&
    filters.sourceId === null &&
    filters.tagId === null &&
    !filters.source;

  return (
    <aside
      aria-label="Navigation des flux et théâtres"
      className="w-64 shrink-0 border-r border-slate-800/90 bg-[#070d1b]/95 overflow-y-auto px-2.5 py-3 flex flex-col gap-5"
    >
      {/* Flux principaux */}
      <section>
        <h2 className="px-2 mb-1.5 text-[10px] font-extrabold uppercase tracking-[0.12em] text-slate-400">
          Flux opérationnels
        </h2>
        <ul className="space-y-0.5">
          <li>
            <button
              type="button"
              onClick={() => resetAllFilters(true)}
              className={`w-full flex items-center justify-between rounded-lg border-l-2 px-2.5 py-1.5 text-xs font-medium transition-colors ${
                isAllActive
                  ? "border-sky-400 bg-sky-500/15 text-sky-100 font-semibold"
                  : "border-transparent text-slate-300 hover:bg-slate-900/90 hover:text-white"
              }`}
            >
              <span className="flex items-center gap-2">
                <Inbox className="h-3.5 w-3.5 text-sky-400" aria-hidden="true" />
                Tous les articles
              </span>
              <span className="ov-tabular text-[11px] text-slate-400">{stats?.articles_total ?? 0}</span>
            </button>
          </li>
          <li>
            <button
              type="button"
              onClick={() => {
                resetAllFilters(true);
                patchFilters({ unreadOnly: true });
              }}
              className={`w-full flex items-center justify-between rounded-lg border-l-2 px-2.5 py-1.5 text-xs font-medium transition-colors ${
                filters.unreadOnly
                  ? "border-sky-400 bg-sky-500/15 text-sky-100 font-semibold"
                  : "border-transparent text-slate-300 hover:bg-slate-900/90 hover:text-white"
              }`}
            >
              <span className="flex items-center gap-2">
                <Layers className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
                Non lus
              </span>
              <span className="ov-tabular rounded-full bg-sky-500/20 border border-sky-500/30 px-1.5 py-0.2 text-[10px] font-bold text-sky-300">
                {stats?.unread_count ?? 0}
              </span>
            </button>
          </li>
          <li>
            <button
              type="button"
              onClick={() => {
                resetAllFilters(false);
                patchFilters({ bookmarkedOnly: true, period: "all" });
              }}
              className={`w-full flex items-center justify-between rounded-lg border-l-2 px-2.5 py-1.5 text-xs font-medium transition-colors ${
                filters.bookmarkedOnly
                  ? "border-amber-400 bg-amber-500/15 text-amber-100 font-semibold"
                  : "border-transparent text-slate-300 hover:bg-slate-900/90 hover:text-white"
              }`}
            >
              <span className="flex items-center gap-2">
                <Bookmark className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                Sélection Revue ⭐
              </span>
              <span className="ov-tabular rounded-full bg-amber-500/20 border border-amber-500/30 px-1.5 py-0.2 text-[10px] font-bold text-amber-300">
                {stats?.bookmarked_count ?? 0}
              </span>
            </button>
          </li>
          <li>
            <button
              type="button"
              onClick={() => {
                resetAllFilters(true);
                patchFilters({ corroboratedOnly: true });
              }}
              className={`w-full flex items-center justify-between rounded-lg border-l-2 px-2.5 py-1.5 text-xs font-medium transition-colors ${
                filters.corroboratedOnly
                  ? "border-emerald-400 bg-emerald-500/15 text-emerald-100 font-semibold"
                  : "border-transparent text-slate-300 hover:bg-slate-900/90 hover:text-white"
              }`}
            >
              <span className="flex items-center gap-2">
                <Link2 className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                Corroborés (≥2 src)
              </span>
            </button>
          </li>
        </ul>
      </section>

      {/* Théâtres géopolitiques */}
      <section>
        <div className="px-2 mb-1.5 flex items-center justify-between">
          <h2 className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
            Théâtres géopolitiques
          </h2>
          <button
            type="button"
            onClick={() => setNewTheaterOpen(true)}
            aria-label="Créer un nouveau théâtre géopolitique"
            className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-sky-300"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>

        <ul className="space-y-0.5">
          {folders.map((folder) => {
            const expanded = expandedFolders.includes(folder.id);
            const isSelected = filters.folderId === folder.id && filters.sourceId === null;
            return (
              <li key={folder.id}>
                <div className="flex items-center gap-0.5">
                  <button
                    type="button"
                    onClick={() => toggleFolderExpanded(folder.id)}
                    aria-expanded={expanded}
                    aria-label={`Déplier ou replier ${folder.name}`}
                    className="p-1.5 text-slate-400 hover:text-slate-100 rounded"
                  >
                    {expanded ? (
                      <ChevronDown className="h-3 w-3" aria-hidden="true" />
                    ) : (
                      <ChevronRight className="h-3 w-3" aria-hidden="true" />
                    )}
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      resetAllFilters(true);
                      patchFilters({ folderId: folder.id });
                    }}
                    className={`flex-1 flex items-center justify-between rounded-lg px-2 py-1.5 text-xs transition-colors text-left ${
                      isSelected ? "bg-sky-500/20 text-sky-200 font-semibold" : "text-slate-300 hover:bg-slate-900"
                    }`}
                  >
                    <span className="flex items-center gap-1.5 truncate">
                      <Folder className="h-3.5 w-3.5 text-sky-400 shrink-0" aria-hidden="true" />
                      <span className="truncate">{folder.name}</span>
                    </span>
                    <span className="text-[11px] text-slate-400 ml-1 shrink-0">
                      {filters.period === "24h" ? folder.count_24h : folder.count_48h || folder.articles_count}
                    </span>
                  </button>
                </div>

                {expanded && folder.sources.length > 0 && (
                  <ul className="ml-6 mt-0.5 space-y-0.5 border-l border-slate-800 pl-2">
                    {folder.sources.map((src) => {
                      const srcActive = filters.sourceId === src.id;
                      return (
                        <li key={src.id}>
                          <button
                            type="button"
                            onClick={() => {
                              resetAllFilters(true);
                              patchFilters({ sourceId: src.id });
                            }}
                            className={`w-full flex items-center justify-between rounded-md px-2 py-1 text-[11px] transition-colors text-left ${
                              srcActive ? "bg-sky-500/20 text-sky-200 font-semibold" : "text-slate-400 hover:bg-slate-900 hover:text-slate-200"
                            }`}
                          >
                            <span className="flex items-center gap-1.5 truncate">
                              <span
                                className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                                  src.consecutive_errors > 3 ? "bg-rose-500" : "bg-emerald-500"
                                }`}
                              />
                              <span className="truncate">{src.name}</span>
                            </span>
                            {src.count_24h > 0 && <span className="text-[10px] text-slate-400">{src.count_24h}</span>}
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </li>
            );
          })}
        </ul>
      </section>

      {/* Tags d'investigation */}
      <section>
        <div className="px-2 mb-1.5 flex items-center justify-between">
          <h2 className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
            Tags d'investigation
          </h2>
          <button
            type="button"
            onClick={() => setNewTagOpen(true)}
            aria-label="Créer un nouveau tag"
            className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-sky-300"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>
        <ul className="space-y-0.5">
          {tags.map((tg) => {
            const active = filters.tagId === tg.id;
            return (
              <li key={tg.id}>
                <button
                  type="button"
                  onClick={() => {
                    resetAllFilters(true);
                    patchFilters({ tagId: tg.id });
                  }}
                  className={`w-full flex items-center justify-between rounded-lg px-2.5 py-1.5 text-xs transition-colors ${
                    active ? "bg-slate-800 text-white font-semibold" : "text-slate-300 hover:bg-slate-900"
                  }`}
                >
                  <span className="flex items-center gap-2 truncate">
                    <span
                      className="h-2.5 w-2.5 rounded-full shrink-0"
                      style={{ backgroundColor: sanitizeHexColor(tg.color) }}
                    />
                    <span className="truncate">#{tg.name}</span>
                  </span>
                  <span className="text-[11px] text-slate-400">{tg.articles_count ?? 0}</span>
                </button>
              </li>
            );
          })}
        </ul>
      </section>

      {/* Vues sauvegardées */}
      <section>
        <div className="px-2 mb-1.5 flex items-center justify-between">
          <h2 className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
            Vues opérationnelles
          </h2>
          <button
            type="button"
            onClick={() => setNewViewOpen(true)}
            aria-label="Enregistrer les filtres actifs en vue"
            className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-sky-300"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>
        <ul className="space-y-0.5">
          {savedViews.map((v) => (
            <li key={v.id} className="group flex items-center gap-1">
              <button
                type="button"
                onClick={() => applySavedView(v.filters_json)}
                className="flex-1 flex items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs text-slate-300 hover:bg-slate-900 hover:text-white text-left truncate"
              >
                <span aria-hidden="true">{v.icon}</span>
                <span className="truncate">{v.name}</span>
              </button>
              <button
                type="button"
                onClick={() => deleteViewMut.mutate(v.id)}
                aria-label={`Supprimer la vue ${v.name}`}
                className="p-1 text-slate-500 hover:text-rose-400 rounded"
              >
                <Trash2 className="h-3 w-3" aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      </section>

      {/* Carte compacte Santé Collecte en pied de volet */}
      <div className="mt-auto pt-3 border-t border-slate-800/80">
        <button
          type="button"
          onClick={() => setActiveSection("sources")}
          className="w-full rounded-xl border border-slate-800/90 bg-[#0d1629] px-3 py-2 text-left hover:border-slate-700 transition-colors"
        >
          <div className="flex items-center justify-between text-[10px] font-extrabold uppercase tracking-wider text-slate-400">
            <span className="inline-flex items-center gap-1.5">
              {(stats?.sources_failing_count ?? 0) > 0 ? (
                <AlertTriangle className="h-3 w-3 text-amber-400" aria-hidden="true" />
              ) : (
                <Radio className="h-3 w-3 text-emerald-400" aria-hidden="true" />
              )}
              Santé Collecte
            </span>
            <span className="ov-tabular text-sky-300">{stats?.sources_active ?? 0} src</span>
          </div>
          <div className="mt-1 text-[10.5px] text-slate-400 ov-tabular">
            {(stats?.sources_failing_count ?? 0) > 0 ? (
              <span className="text-amber-300 font-semibold">
                {stats?.sources_failing_count} source(s) à vérifier →
              </span>
            ) : (
              <span className="text-emerald-300/90">Flux nominaux · {stats?.articles_24h ?? 0} dép./24h</span>
            )}
          </div>
        </button>
      </div>

      {/* Modale Nouveau Théâtre */}
      <ModalDialog
        open={newTheaterOpen}
        onClose={() => setNewTheaterOpen(false)}
        title="Nouveau Théâtre Géopolitique"
        subtitle="Regroupe des mots-clés multi-moteurs et des sources RSS/Web Feeds."
        maxWidthClass="w-full max-w-md"
      >
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (theaterName.trim()) createFolderMut.mutate();
          }}
        >
          <div>
            <label htmlFor="th-name" className="block text-xs font-semibold text-slate-300 mb-1">
              Nom du théâtre *
            </label>
            <input
              id="th-name"
              required
              value={theaterName}
              onChange={(e) => setTheaterName(e.target.value)}
              placeholder="ex: Soudan / Mer Rouge Nord"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div>
            <label htmlFor="th-kws" className="block text-xs font-semibold text-slate-300 mb-1">
              Mots-clés de veille (séparés par virgules)
            </label>
            <input
              id="th-kws"
              value={theaterKeywords}
              onChange={(e) => setTheaterKeywords(e.target.value)}
              placeholder="ex: Soudan, Port-Soudan, RSF"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div>
            <label htmlFor="th-url" className="block text-xs font-semibold text-slate-300 mb-1">
              URL d'un site média local optionnel (auto-découverte RSS)
            </label>
            <input
              id="th-url"
              type="url"
              value={theaterUrl}
              onChange={(e) => setTheaterUrl(e.target.value)}
              placeholder="https://sudantribune.com"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setNewTheaterOpen(false)}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-semibold text-slate-300 hover:bg-slate-800"
            >
              Annuler
            </button>
            <button
              type="submit"
              disabled={createFolderMut.isPending}
              className="rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-60"
            >
              Créer le théâtre
            </button>
          </div>
        </form>
      </ModalDialog>

      {/* Modale Nouveau Tag */}
      <ModalDialog
        open={newTagOpen}
        onClose={() => setNewTagOpen(false)}
        title="Nouveau Tag d'Investigation"
        maxWidthClass="w-full max-w-sm"
      >
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (tagName.trim()) createTagMut.mutate();
          }}
        >
          <div>
            <label htmlFor="tag-name" className="block text-xs font-semibold text-slate-300 mb-1">
              Libellé du tag *
            </label>
            <input
              id="tag-name"
              required
              value={tagName}
              onChange={(e) => setTagName(e.target.value)}
              placeholder="ex: Frontière Nord"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div>
            <label htmlFor="tag-color" className="block text-xs font-semibold text-slate-300 mb-1">
              Couleur
            </label>
            <input
              id="tag-color"
              type="color"
              value={tagColor}
              onChange={(e) => setTagColor(e.target.value)}
              className="h-9 w-20 cursor-pointer rounded border border-slate-700 bg-slate-950"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setNewTagOpen(false)}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-semibold text-slate-300"
            >
              Annuler
            </button>
            <button
              type="submit"
              className="rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-sky-500"
            >
              Créer
            </button>
          </div>
        </form>
      </ModalDialog>

      {/* Modale Enregistrer Vue */}
      <ModalDialog
        open={newViewOpen}
        onClose={() => setNewViewOpen(false)}
        title="Enregistrer la vue opérationnelle"
        subtitle="Sauvegarde votre combinaison actuelle de filtres pour un accès 1-clic."
        maxWidthClass="w-full max-w-sm"
      >
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (viewName.trim()) createViewMut.mutate();
          }}
        >
          <div>
            <label htmlFor="sv-name" className="block text-xs font-semibold text-slate-300 mb-1">
              Nom de la vue *
            </label>
            <input
              id="sv-name"
              required
              value={viewName}
              onChange={(e) => setViewName(e.target.value)}
              placeholder="ex: Veille Érythrée Cotée"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div>
            <label htmlFor="sv-icon" className="block text-xs font-semibold text-slate-300 mb-1">
              Icône / Emoji
            </label>
            <input
              id="sv-icon"
              value={viewIcon}
              onChange={(e) => setViewIcon(e.target.value)}
              className="w-24 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setNewViewOpen(false)}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-semibold text-slate-300"
            >
              Annuler
            </button>
            <button
              type="submit"
              className="rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-sky-500"
            >
              Enregistrer
            </button>
          </div>
        </form>
      </ModalDialog>
    </aside>
  );
}
