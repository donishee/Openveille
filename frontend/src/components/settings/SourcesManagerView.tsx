import { useState } from "react";
import {
  Check,
  Download,
  Globe,
  Plus,
  RefreshCw,
  Rss,
  Search,
  Send,
  Trash2,
  Upload,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import type { SourceItem } from "../../types/api";
import { SOURCE_GRADE_OPTIONS } from "../../utils/safe";
import { ModalDialog } from "../ui/ModalDialog";
import { AudioTranscriberPanel } from "./AudioTranscriberPanel";
import { SourcesHealthPanel } from "./SourcesHealthPanel";
import { PageMonitorsPanel, YouTubePanel } from "./YouTubeAndMonitorsPanels";

export function SourcesManagerView() {
  const [tab, setTab] = useState<"health" | "list" | "discover" | "webfeed" | "youtube" | "audio" | "monitors" | "catalog" | "opml">("health");

  // Auto-discovery RSS
  const [discUrl, setDiscUrl] = useState("");
  const [discFolder, setDiscFolder] = useState<number | "">("");

  // Web Feed (Site sans RSS)
  const [wfUrl, setWfUrl] = useState("");
  const [wfName, setWfName] = useState("");
  const [wfSelector, setWfSelector] = useState("");
  const [wfFolder, setWfFolder] = useState<number | "">("");

  // Telegram OSINT
  const [tgHandle, setTgHandle] = useState("");
  const [tgName, setTgName] = useState("");
  const [tgFolder, setTgFolder] = useState<number | "">("");

  // Confirmation suppression source
  const [deleteTarget, setDeleteTarget] = useState<SourceItem | null>(null);
  const [deleteArticlesFlag, setDeleteArticlesFlag] = useState(false);

  const pushToast = useDeskStore((s) => s.pushToast);
  const queryClient = useQueryClient();

  const sourcesQuery = useQuery({ queryKey: ["sources"], queryFn: ({ signal }) => api.getSources(signal) });
  const foldersQuery = useQuery({ queryKey: ["folders"], queryFn: ({ signal }) => api.getFolders(signal) });
  const catalogQuery = useQuery({
    queryKey: ["sources-catalog"],
    enabled: tab === "catalog",
    queryFn: () => api.getCatalog(),
  });

  const discoverMut = useMutation({
    mutationFn: () => api.discoverFeed(discUrl.trim()),
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const previewWfMut = useMutation({
    mutationFn: () => api.previewWebFeed(wfUrl.trim(), wfSelector.trim() || undefined),
    onSuccess: (res) => {
      if (res.site_title && !wfName) setWfName(res.site_title);
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const addSourceMut = useMutation({
    mutationFn: (payload: Record<string, unknown>) => api.createSource(payload),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["sources"] });
      queryClient.invalidateQueries({ queryKey: ["folders"] });
      pushToast(res.message || "Source abonnée avec succès.", "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const addTelegramMut = useMutation({
    mutationFn: () =>
      api.addTelegramChannel({
        handle: tgHandle.trim(),
        name: tgName.trim() || undefined,
        folder_id: tgFolder === "" ? null : Number(tgFolder),
      }),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["sources"] });
      queryClient.invalidateQueries({ queryKey: ["folders"] });
      pushToast(`Canal ${res.name} ajouté.`, "success");
      setTgHandle("");
      setTgName("");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const syncMut = useMutation({
    mutationFn: (id: number) => api.syncSource(id),
    onSuccess: (res) => pushToast(res.message, "info"),
  });

  const toggleMut = useMutation({
    mutationFn: (id: number) => api.toggleSource(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["sources"] }),
  });

  const moveFolderMut = useMutation({
    mutationFn: ({ id, folderId }: { id: number; folderId: number | null }) => api.moveSourceFolder(id, folderId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["sources"] });
      queryClient.invalidateQueries({ queryKey: ["folders"] });
      pushToast("Théâtre mis à jour.", "success");
    },
  });

  const reliabilityMut = useMutation({
    mutationFn: ({ id, grade }: { id: number; grade: string }) => api.updateSourceReliability(id, grade),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["sources"] });
      pushToast("Grade de fiabilité OTAN de la source mis à jour.", "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const deleteMut = useMutation({
    mutationFn: () => api.deleteSource(deleteTarget!.id, deleteArticlesFlag, true),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["sources"] });
      queryClient.invalidateQueries({ queryKey: ["folders"] });
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      pushToast(res.message, "info");
      setDeleteTarget(null);
      setDeleteArticlesFlag(false);
    },
  });

  const installCatalogMut = useMutation({
    mutationFn: (urls: string[]) => api.installCatalog(urls),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["sources"] });
      queryClient.invalidateQueries({ queryKey: ["sources-catalog"] });
      queryClient.invalidateQueries({ queryKey: ["folders"] });
      pushToast(`${res.installed_count} source(s) installée(s) depuis le catalogue.`, "success");
    },
  });

  const importOpmlMut = useMutation({
    mutationFn: (file: File) => api.importOpml(file),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["sources"] });
      pushToast(res.message, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const sources = sourcesQuery.data ?? [];
  const folders = foldersQuery.data ?? [];

  return (
    <main className="flex-1 overflow-y-auto p-5 max-w-7xl mx-auto w-full space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-extrabold text-white flex items-center gap-2">
            <Rss className="h-5 w-5 text-emerald-400" aria-hidden="true" />
            Gestion des Sources OSINT, Web Feeds &amp; OPML
          </h1>
          <p className="text-xs text-slate-400 mt-0.5">
            Flux RSS/Atom directs, Web Feeds pour sites institutionnels sans RSS, canaux Telegram publics et import/export OPML 2.0.
          </p>
        </div>

        <div role="tablist" className="flex flex-wrap rounded-xl border border-slate-800 bg-slate-900 p-1 gap-1">
          {[
            { id: "health" as const, label: "Santé des sources" },
            { id: "list" as const, label: `Abonnements (${sources.length})` },
            { id: "discover" as const, label: "RSS & Telegram" },
            { id: "webfeed" as const, label: "Web Feeds" },
            { id: "youtube" as const, label: "YouTube" },
            { id: "audio" as const, label: "Radio / Audio" },
            { id: "monitors" as const, label: "Diff / PDF" },
            { id: "catalog" as const, label: "Catalogue" },
            { id: "opml" as const, label: "OPML" },
          ].map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={tab === t.id}
              onClick={() => setTab(t.id)}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold ${
                tab === t.id ? "bg-sky-600 text-white" : "text-slate-300 hover:text-white"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {/* ONGLET 0 : SANTÉ DES SOURCES (T2.3) */}
      {tab === "health" && <SourcesHealthPanel />}

      {/* ONGLET 1 : TABLE DES SOURCES */}
      {tab === "list" && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/75 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 bg-slate-950/60 text-slate-400">
              <tr>
                <th scope="col" className="px-4 py-3">Source</th>
                <th scope="col" className="px-4 py-3">Type</th>
                <th scope="col" className="px-4 py-3">Fiabilité OTAN</th>
                <th scope="col" className="px-4 py-3">Théâtre</th>
                <th scope="col" className="px-4 py-3">Santé &amp; Volume</th>
                <th scope="col" className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {sources.map((src) => (
                <tr key={src.id} className={!src.is_active ? "opacity-55" : ""}>
                  <td className="px-4 py-2.5">
                    <div className="font-semibold text-slate-100">{src.name}</div>
                    <div className="text-[10px] text-slate-400 truncate max-w-xs">{src.feed_url}</div>
                  </td>
                  <td className="px-4 py-2.5">
                    <span
                      className={`rounded px-2 py-0.5 text-[10px] font-bold ${
                        src.source_type === "youtube"
                          ? "bg-rose-500/20 text-rose-300"
                          : src.source_type === "web_feed"
                            ? "bg-pink-500/20 text-pink-300"
                            : src.source_type === "osint_terrain"
                              ? "bg-cyan-500/20 text-cyan-300"
                              : src.source_type === "officiel"
                                ? "bg-blue-500/20 text-blue-300"
                                : "bg-slate-800 text-slate-300"
                      }`}
                    >
                      {src.source_type === "youtube"
                        ? "YouTube"
                        : src.source_type === "web_feed"
                          ? "Web Feed"
                          : src.source_type === "osint_terrain"
                            ? "Telegram"
                            : src.source_type === "officiel"
                              ? "Officiel"
                              : "RSS Direct"}
                    </span>
                  </td>
                  <td className="px-4 py-2.5">
                    <select
                      aria-label={`Fiabilité OTAN pour ${src.name}`}
                      value={src.reliability_grade || ""}
                      onChange={(e) => reliabilityMut.mutate({ id: src.id, grade: e.target.value })}
                      className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] font-semibold text-blue-200"
                    >
                      {SOURCE_GRADE_OPTIONS.map((g) => (
                        <option key={g.code} value={g.code}>
                          {g.code ? `Source ${g.code}` : "—"}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td className="px-4 py-2.5">
                    <select
                      aria-label={`Théâtre pour ${src.name}`}
                      value={src.folder_id ?? ""}
                      onChange={(e) =>
                        moveFolderMut.mutate({
                          id: src.id,
                          folderId: e.target.value ? Number(e.target.value) : null,
                        })
                      }
                      className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-200"
                    >
                      <option value="">Sans théâtre</option>
                      {folders.map((f) => (
                        <option key={f.id} value={f.id}>
                          {f.name}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td className="px-4 py-2.5">
                    <div className="flex items-center gap-2">
                      <span
                        className={`h-2 w-2 rounded-full ${
                          src.consecutive_errors >= 5 ? "bg-rose-500" : src.consecutive_errors > 0 ? "bg-amber-400" : "bg-emerald-500"
                        }`}
                      />
                      <span className="text-slate-300">
                        {src.articles_24h}/24h ({src.articles_count} tot.)
                      </span>
                    </div>
                    {src.last_error && (
                      <div className="text-[10px] text-rose-400 truncate max-w-[200px]" title={src.last_error}>
                        {src.last_error}
                      </div>
                    )}
                  </td>
                  <td className="px-4 py-2.5 text-right space-x-1.5 whitespace-nowrap">
                    <button
                      type="button"
                      onClick={() => syncMut.mutate(src.id)}
                      aria-label={`Synchroniser ${src.name}`}
                      className="rounded border border-slate-700 p-1.5 text-slate-300 hover:bg-slate-800"
                    >
                      <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                    <button
                      type="button"
                      onClick={() => toggleMut.mutate(src.id)}
                      className="rounded border border-slate-700 px-2 py-1 text-[11px] text-slate-200 hover:bg-slate-800"
                    >
                      {src.is_active ? "Pause" : "Activer"}
                    </button>
                    <button
                      type="button"
                      onClick={() => setDeleteTarget(src)}
                      aria-label={`Supprimer ${src.name}`}
                      className="rounded border border-rose-500/30 p-1.5 text-rose-400 hover:bg-rose-500/20"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* ONGLET 2 : AUTO-DÉCOUVERTE RSS + TELEGRAM */}
      {tab === "discover" && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 space-y-3">
            <h2 className="text-sm font-bold text-white flex items-center gap-2">
              <Search className="h-4 w-4 text-sky-400" aria-hidden="true" />
              Ajouter un site web (détection auto du flux RSS)
            </h2>
            <p className="text-[11px] text-slate-400">
              Tapez simplement le nom du site (ex : <code className="text-sky-300">addisstandard.com</code>, <code className="text-sky-300">dawan.africa</code> ou <code className="text-sky-300">lanation.dj</code>) — <em>Feed</em> et <em>RSS</em> désignent la même chose. Si Cloudflare bloque le flux direct, un relais RSS de secours est proposé automatiquement.
            </p>
            <form
              className="flex gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                if (discUrl.trim()) discoverMut.mutate();
              }}
            >
              <input
                required
                value={discUrl}
                onChange={(e) => setDiscUrl(e.target.value)}
                placeholder="addisstandard.com ou lanation.dj (sans https:// obligatoire)"
                className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
              />
              <button
                type="submit"
                disabled={discoverMut.isPending}
                className="rounded-lg bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-500"
              >
                {discoverMut.isPending ? "Scan..." : "Détecter"}
              </button>
            </form>

            <div>
              <label htmlFor="disc-folder" className="block text-[11px] text-slate-400 mb-1">
                Théâtre de destination :
              </label>
              <select
                id="disc-folder"
                value={discFolder}
                onChange={(e) => setDiscFolder(e.target.value ? Number(e.target.value) : "")}
                className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              >
                <option value="">(Aucun théâtre)</option>
                {folders.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.name}
                  </option>
                ))}
              </select>
            </div>

            {discoverMut.data && (
              <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-3 space-y-2.5">
                {discoverMut.data.success && discoverMut.data.discovered_feeds ? (
                  discoverMut.data.discovered_feeds.map((f) => (
                    <div key={f.feed_url} className="flex items-center justify-between gap-2 border-b border-slate-800 pb-2 last:border-0">
                      <div className="min-w-0">
                        <div className="text-xs font-bold text-slate-100 flex items-center gap-1.5 flex-wrap">
                          <span>{f.name}</span>
                          <span
                            className={`rounded px-1.5 py-0.2 text-[10px] font-semibold ${
                              f.type === "google_news_mirror"
                                ? "bg-amber-500/20 text-amber-300"
                                : "bg-emerald-500/20 text-emerald-300"
                            }`}
                          >
                            {f.type === "google_news_mirror" ? "Relais anti-Cloudflare" : f.type.toUpperCase()}
                          </span>
                        </div>
                        <div className="text-[10px] text-slate-400 truncate">{f.feed_url}</div>
                        <div className="text-[10px] text-emerald-400">{f.entries_count} articles détectés</div>
                      </div>
                      <button
                        type="button"
                        onClick={() =>
                          addSourceMut.mutate({
                            name: f.name,
                            feed_url: f.feed_url,
                            site_url: discoverMut.data.site_url,
                            favicon_url: discoverMut.data.favicon_url,
                            folder_id: discFolder === "" ? null : Number(discFolder),
                            source_type: "presse_indep",
                          })
                        }
                        className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 shrink-0"
                      >
                        S'abonner
                      </button>
                    </div>
                  ))
                ) : (
                  <div className="text-xs text-amber-300 space-y-2">
                    <p>{discoverMut.data.message}</p>
                    {discoverMut.data.web_feed_available && (
                      <button
                        type="button"
                        onClick={() => {
                          setWfUrl(discoverMut.data.site_url);
                          setWfName(discoverMut.data.site_title || "");
                          setTab("webfeed");
                        }}
                        className="rounded-lg bg-pink-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-pink-500"
                      >
                        Configurer en Web Feed (Site sans RSS) →
                      </button>
                    )}
                  </div>
                )}
              </div>
            )}
          </section>

          <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 space-y-3">
            <h2 className="text-sm font-bold text-white flex items-center gap-2">
              <Send className="h-4 w-4 text-cyan-400" aria-hidden="true" />
              Ajouter un Canal Public Telegram OSINT
            </h2>
            <form
              className="space-y-3"
              onSubmit={(e) => {
                e.preventDefault();
                if (tgHandle.trim()) addTelegramMut.mutate();
              }}
            >
              <div>
                <label htmlFor="tg-handle" className="block text-xs font-semibold text-slate-300 mb-1">
                  Handle ou lien t.me *
                </label>
                <input
                  id="tg-handle"
                  required
                  value={tgHandle}
                  onChange={(e) => setTgHandle(e.target.value)}
                  placeholder="@TikvahEthiopia ou https://t.me/s/MilitantWire"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
                />
              </div>
              <div className="grid grid-cols-2 gap-2.5">
                <div>
                  <label htmlFor="tg-name" className="block text-xs font-semibold text-slate-300 mb-1">
                    Libellé affiché
                  </label>
                  <input
                    id="tg-name"
                    value={tgName}
                    onChange={(e) => setTgName(e.target.value)}
                    placeholder="Optionnel"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
                  />
                </div>
                <div>
                  <label htmlFor="tg-folder" className="block text-xs font-semibold text-slate-300 mb-1">
                    Théâtre
                  </label>
                  <select
                    id="tg-folder"
                    value={tgFolder}
                    onChange={(e) => setTgFolder(e.target.value ? Number(e.target.value) : "")}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-xs text-slate-100"
                  >
                    <option value="">(Aucun)</option>
                    {folders.map((f) => (
                      <option key={f.id} value={f.id}>
                        {f.name}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <button
                type="submit"
                disabled={addTelegramMut.isPending}
                className="rounded-lg bg-cyan-600 px-4 py-2 text-xs font-semibold text-white hover:bg-cyan-500"
              >
                Abonner le canal Telegram
              </button>
            </form>
          </section>
        </div>
      )}

      {/* ONGLET 3 : WEB FEEDS (SITES OFFICIELS SANS RSS) */}
      {tab === "webfeed" && (
        <section className="rounded-xl border border-pink-500/30 bg-slate-900/75 p-5 space-y-4">
          <div>
            <h2 className="text-sm font-bold text-white flex items-center gap-2">
              <Globe className="h-4 w-4 text-pink-400" aria-hidden="true" />
              Web Feeds — Surveiller un Site Institutionnel / Officiel sans Flux RSS
            </h2>
            <p className="text-xs text-slate-400 mt-1">
              Idéal pour les portails ministériels, présidences, autorités portuaires (DPFZA), états-majors ou ambassades qui ne publient pas de RSS.
            </p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div>
              <label htmlFor="wf-url" className="block text-xs font-semibold text-slate-300 mb-1">
                URL de la page de communiqués / actualités *
              </label>
              <input
                id="wf-url"
                value={wfUrl}
                onChange={(e) => setWfUrl(e.target.value)}
                placeholder="https://www.presidence.dj/actualites ou https://dpfza.gov.dj/news"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
              />
            </div>
            <div>
              <label htmlFor="wf-selector" className="block text-xs font-semibold text-slate-300 mb-1">
                Sélecteur CSS optionnel (laisser vide = détection automatique)
              </label>
              <input
                id="wf-selector"
                value={wfSelector}
                onChange={(e) => setWfSelector(e.target.value)}
                placeholder="ex: article h2 a, .press-release a"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 font-mono"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              onClick={() => previewWfMut.mutate()}
              disabled={!wfUrl.trim() || previewWfMut.isPending}
              className="rounded-lg bg-pink-600 px-4 py-2 text-xs font-semibold text-white hover:bg-pink-500 disabled:opacity-50"
            >
              {previewWfMut.isPending ? "Analyse DOM..." : "Tester l'extraction en direct"}
            </button>
          </div>

          {previewWfMut.data && (
            <div className="rounded-xl border border-slate-800 bg-slate-950/80 p-4 space-y-3">
              {previewWfMut.data.success ? (
                <>
                  <div className="flex flex-wrap items-end justify-between gap-3 border-b border-slate-800 pb-3">
                    <div className="flex flex-wrap items-center gap-2.5 flex-1">
                      <input
                        value={wfName}
                        onChange={(e) => setWfName(e.target.value)}
                        placeholder="Nom de la source Web Feed"
                        className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-100 min-w-[220px]"
                      />
                      <select
                        value={wfFolder}
                        onChange={(e) => setWfFolder(e.target.value ? Number(e.target.value) : "")}
                        className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100"
                      >
                        <option value="">Théâtre cible...</option>
                        {folders.map((f) => (
                          <option key={f.id} value={f.id}>
                            {f.name}
                          </option>
                        ))}
                      </select>
                    </div>
                    <button
                      type="button"
                      onClick={() =>
                        addSourceMut.mutate({
                          name: wfName.trim() || previewWfMut.data.site_title || "Web Feed Officiel",
                          feed_url: previewWfMut.data.url,
                          site_url: previewWfMut.data.url,
                          category: "Institutionnel",
                          color: "#ec4899",
                          source_type: "web_feed",
                          css_selector: wfSelector.trim() || null,
                          folder_id: wfFolder === "" ? null : Number(wfFolder),
                        })
                      }
                      className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500"
                    >
                      <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                      Activer ce Web Feed ({previewWfMut.data.count} articles détectés)
                    </button>
                  </div>
                  <ul className="space-y-1.5 text-xs">
                    {previewWfMut.data.items.slice(0, 8).map((it) => (
                      <li key={it.link} className="text-slate-200 truncate">
                        • <strong>{it.title}</strong>{" "}
                        <span className="text-[10px] text-slate-500">({it.link})</span>
                      </li>
                    ))}
                  </ul>
                </>
              ) : (
                <p className="text-xs text-rose-300">{previewWfMut.data.error}</p>
              )}
            </div>
          )}
        </section>
      )}

      {/* ONGLET 4 : CATALOGUE RÉGIONAL */}
      {tab === "catalog" && (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
          {(catalogQuery.data ?? []).map((item) => (
            <div key={item.feed_url} className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 flex flex-col gap-2">
              <div className="flex items-start justify-between gap-2">
                <h3 className="text-xs font-bold text-slate-100">{item.name}</h3>
                <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-semibold text-sky-300">
                  {item.region}
                </span>
              </div>
              <p className="text-[11px] text-slate-400 flex-1">{item.description}</p>
              <div className="pt-2 border-t border-slate-800/70 flex justify-end">
                {item.is_installed ? (
                  <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-400">
                    <Check className="h-3.5 w-3.5" aria-hidden="true" /> Installée
                  </span>
                ) : (
                  <button
                    type="button"
                    onClick={() => installCatalogMut.mutate([item.feed_url])}
                    className="rounded-lg bg-sky-600 px-3 py-1 text-[11px] font-semibold text-white hover:bg-sky-500"
                  >
                    Installer
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* ONGLET 5 : OPML 2.0 */}
      {tab === "opml" && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-5 space-y-3">
            <h2 className="text-sm font-bold text-white flex items-center gap-2">
              <Upload className="h-4 w-4 text-sky-400" aria-hidden="true" />
              Importer un fichier OPML 2.0 (Inoreader / Feedly)
            </h2>
            <p className="text-xs text-slate-400">
              Analyse sécurisée via `defusedxml` (limite 5 Mo) avec lancement automatique de la collecte post-import.
            </p>
            <input
              type="file"
              accept=".opml,.xml"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) importOpmlMut.mutate(file);
              }}
              className="block w-full text-xs text-slate-300 file:mr-3 file:rounded-lg file:border-0 file:bg-sky-600 file:px-3 file:py-2 file:text-xs file:font-semibold file:text-white hover:file:bg-sky-500"
            />
          </section>

          <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-5 space-y-3">
            <h2 className="text-sm font-bold text-white flex items-center gap-2">
              <Download className="h-4 w-4 text-emerald-400" aria-hidden="true" />
              Exporter tous vos abonnements en OPML 2.0
            </h2>
            <p className="text-xs text-slate-400">
              Export XML 100 % conforme (échappement strict) réimportable dans tout agrégateur.
            </p>
            <a
              href="/api/sources/opml-export"
              download="openveille_sources.opml"
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-500"
            >
              <Download className="h-3.5 w-3.5" aria-hidden="true" />
              Télécharger openveille_sources.opml
            </a>
          </section>
        </div>
      )}

      {/* ONGLET YOUTUBE (+ SOUS-TITRES FR) */}
      {tab === "youtube" && <YouTubePanel folders={folders} />}

      {/* ONGLET TRANSCRIPTION RADIO / TV / AUDIO WHISPER CPU (T4.2) */}
      {tab === "audio" && <AudioTranscriberPanel />}

      {/* ONGLET SURVEILLANCE PAGES & PDF (DIFF TRACKER) */}
      {tab === "monitors" && <PageMonitorsPanel />}

      {/* Modale suppression source */}
      <ModalDialog
        open={deleteTarget !== null}
        onClose={() => setDeleteTarget(null)}
        title={`Supprimer la source « ${deleteTarget?.name || ""} » ?`}
        maxWidthClass="w-full max-w-md"
      >
        <div className="space-y-4">
          <label className="flex items-start gap-2.5 text-xs text-slate-200 cursor-pointer">
            <input
              type="checkbox"
              checked={deleteArticlesFlag}
              onChange={(e) => setDeleteArticlesFlag(e.target.checked)}
              className="mt-0.5 h-4 w-4 accent-rose-500"
            />
            <span>Supprimer aussi les dépêches non étoilées de cette source (les articles ⭐ restent protégés).</span>
          </label>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setDeleteTarget(null)}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-semibold text-slate-300"
            >
              Annuler
            </button>
            <button
              type="button"
              onClick={() => deleteMut.mutate()}
              className="rounded-lg bg-rose-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-rose-500"
            >
              Confirmer la suppression
            </button>
          </div>
        </div>
      </ModalDialog>
    </main>
  );
}
