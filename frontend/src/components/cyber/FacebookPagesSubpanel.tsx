import { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  Fingerprint,
  Globe,
  Loader2,
  MessageSquare,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Rss,
  ScanFace,
  ScanSearch,
  Search,
  Share2,
  ThumbsUp,
  Trash2,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import { useSocmintStore } from "../../stores/useSocmintStore";
import type { FacebookWatchedPage } from "../../types/api";
import { formatRelativeTime, getCleanArticleUrl } from "../../utils/safe";
import { ChronoHeatmapGrid } from "./SocmintForensicsSubpanels";

export function FacebookPagesSubpanel({
  onPivotUsername,
  onPivotAvatarUrl,
  onSendImageToVerify,
  onSendTextToStylometry,
  onSendTextToThread,
}: {
  onPivotUsername: (handle: string) => void;
  onPivotAvatarUrl: (url: string, label: string) => void;
  onSendImageToVerify: (imgUrl: string) => void;
  onSendTextToStylometry: (text: string, label?: string) => void;
  onSendTextToThread: (text: string, platform?: string) => void;
}) {
  const pushToast = useDeskStore((s) => s.pushToast);
  const qc = useQueryClient();

  const selectedPageId = useSocmintStore((s) => s.fbSelectedPageId);
  const searchQuery = useSocmintStore((s) => s.fbSearchQuery);
  const patchSocmint = useSocmintStore((s) => s.patch);

  const [pageInput, setPageInput] = useState("");
  const [category, setCategory] = useState("Veille SOCMINT");
  const [rssUrl, setRssUrl] = useState("");
  const [showRssField, setShowRssField] = useState(false);
  const [syncToDesk, setSyncToDesk] = useState(true);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [pollingPageId, setPollingPageId] = useState<number | null>(null);

  const pagesQuery = useQuery({
    queryKey: ["socmint-fb-pages"],
    queryFn: () => api.listSocmintFacebookPages(),
  });

  const postsQuery = useQuery({
    queryKey: ["socmint-fb-posts", selectedPageId, searchQuery],
    queryFn: () =>
      api.listSocmintFacebookPosts({
        page_id: selectedPageId,
        q: searchQuery.trim() || undefined,
        limit: 80,
      }),
  });

  const invalidateAll = () => {
    qc.invalidateQueries({ queryKey: ["socmint-fb-pages"] });
    qc.invalidateQueries({ queryKey: ["socmint-fb-posts"] });
    qc.invalidateQueries({ queryKey: ["articles"] });
  };

  const addMut = useMutation({
    mutationFn: () =>
      api.addSocmintFacebookPage({
        page_input: pageInput.trim(),
        category: category.trim() || "Veille SOCMINT",
        rss_url: rssUrl.trim(),
        sync_to_desk: syncToDesk,
      }),
    onSuccess: (res) => {
      setPageInput("");
      setRssUrl("");
      patchSocmint({ fbSelectedPageId: res.page.id });
      invalidateAll();
      if (res.status === "ok") {
        pushToast(
          `Page « ${res.page.display_name} » suivie : ${res.new_posts} nouvelle(s) publication(s) capturée(s).`,
          "success"
        );
      } else {
        pushToast(
          `Page ajoutée mais collecte restreinte : ${res.error || res.status}`,
          "warning"
        );
      }
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const pollOneMut = useMutation({
    mutationFn: (pageId: number) => {
      setPollingPageId(pageId);
      return api.pollSocmintFacebookPage(pageId);
    },
    onSuccess: (res) => {
      setPollingPageId(null);
      invalidateAll();
      pushToast(
        `${res.page.display_name} : ${res.new_posts} nouvelle(s) publication(s), ${res.total_posts} au total.`,
        res.status === "ok" ? "success" : "warning"
      );
    },
    onError: (e: Error) => {
      setPollingPageId(null);
      pushToast(e.message, "error");
    },
  });

  const pollAllMut = useMutation({
    mutationFn: () => api.pollAllSocmintFacebookPages(),
    onSuccess: (res) => {
      invalidateAll();
      pushToast(
        `Veille Facebook actualisée : ${res.polled} page(s) vérifiée(s), ${res.new_posts} nouvelle(s) publication(s).`,
        "success"
      );
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const toggleMut = useMutation({
    mutationFn: ({ id, patch }: { id: number; patch: { is_active?: boolean; sync_to_desk?: boolean } }) =>
      api.updateSocmintFacebookPage(id, patch),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["socmint-fb-pages"] });
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const deleteMut = useMutation({
    mutationFn: (id: number) => api.deleteSocmintFacebookPage(id),
    onSuccess: (_res, deletedId) => {
      setConfirmDeleteId(null);
      if (selectedPageId === deletedId) {
        patchSocmint({ fbSelectedPageId: null });
      }
      invalidateAll();
      pushToast("Page Facebook retirée de la surveillance.", "info");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const pages = pagesQuery.data || [];
  const selectedPage: FacebookWatchedPage | undefined = pages.find((p) => p.id === selectedPageId);
  const feed = postsQuery.data;
  const posts = feed?.posts || [];

  return (
    <div className="space-y-4">
      {/* Formulaire d'ajout d'une page publique Facebook */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (pageInput.trim() && !addMut.isPending) addMut.mutate();
        }}
        className="rounded-xl border border-blue-500/35 bg-slate-900/85 p-4 space-y-3"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-xs font-extrabold uppercase tracking-wider text-blue-300 flex items-center gap-1.5">
              <Globe className="h-4 w-4" aria-hidden="true" />
              Suivi de Pages Publiques Facebook — SOCMINT Continu (0 Compte · 0 Clé API)
            </h3>
            <p className="text-[11px] text-slate-400 mt-0.5">
              Ajoutez des <strong>pages publiques Facebook</strong> (institutions, médias, comptes d&apos;influence) : OpenVeille lit les publications publiques exposées sans connexion et <strong>archive automatiquement chaque nouveau post toutes les 25 min</strong>.
            </p>
          </div>
          {pages.length > 0 && (
            <button
              type="button"
              disabled={pollAllMut.isPending}
              onClick={() => pollAllMut.mutate()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-blue-500/40 bg-blue-950/50 px-3 py-1.5 text-[11px] font-bold text-blue-200 hover:bg-blue-900/50 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${pollAllMut.isPending ? "animate-spin" : ""}`} />
              <span>{pollAllMut.isPending ? "Collecte en cours..." : `Tout actualiser (${pages.length})`}</span>
            </button>
          )}
        </div>

        <div className="flex flex-wrap gap-2">
          <input
            type="text"
            value={pageInput}
            onChange={(e) => setPageInput(e.target.value)}
            placeholder="URL ou nom de page publique (ex: PresidenceDjibouti, LaNationDj ou https://www.facebook.com/...)"
            className="flex-1 min-w-[240px] rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white placeholder:text-slate-500"
            required
          />
          <select
            aria-label="Catégorie de la page Facebook"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-xs text-slate-200"
          >
            <option value="Veille SOCMINT">Veille SOCMINT</option>
            <option value="Institutions">Institutions</option>
            <option value="Médias & Presse">Médias &amp; Presse</option>
            <option value="Influence / Opinion">Influence / Opinion</option>
            <option value="Terrain / Local">Terrain / Local</option>
          </select>
          <button
            type="submit"
            disabled={addMut.isPending || !pageInput.trim()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-4 py-2 text-xs font-bold text-white hover:bg-blue-500 disabled:opacity-50"
          >
            {addMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />}
            <span>{addMut.isPending ? "Connexion publique..." : "Suivre & Collecter"}</span>
          </button>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-300">
          <label className="inline-flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={syncToDesk}
              onChange={(e) => setSyncToDesk(e.target.checked)}
              className="rounded border-slate-600 bg-slate-900 accent-blue-500"
            />
            <span>Afficher aussi les nouvelles publications sur le <strong>Desk Principal</strong> (Auto-FR, FTS5, Dossiers)</span>
          </label>
          <button
            type="button"
            onClick={() => setShowRssField((v) => !v)}
            className="inline-flex items-center gap-1 text-[10.5px] text-cyan-300 hover:underline"
          >
            <Rss className="h-3 w-3" /> {showRssField ? "Masquer flux RSS optionnel" : "+ Ajouter un flux RSS passerelle (optionnel)"}
          </button>
        </div>

        {showRssField && (
          <input
            type="url"
            value={rssUrl}
            onChange={(e) => setRssUrl(e.target.value)}
            placeholder="Optionnel : URL RSS passerelle (ex: RSSHub / RSS.app / FetchRSS) pour récupérer 20+ posts historiques d'un coup"
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-200 placeholder:text-slate-500"
          />
        )}
      </form>

      {/* Liste des Pages Suivies */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-3.5 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-xs font-extrabold uppercase tracking-wider text-slate-300">
            Pages Facebook Suivies ({pages.length})
          </span>
          {selectedPageId !== null && (
            <button
              type="button"
              onClick={() => patchSocmint({ fbSelectedPageId: null })}
              className="text-[11px] font-bold text-blue-300 hover:underline"
            >
              Afficher toutes les pages
            </button>
          )}
        </div>

        {pagesQuery.isLoading ? (
          <div className="flex items-center gap-2 text-xs text-slate-400 py-2">
            <Loader2 className="h-3.5 w-3.5 animate-spin" /> Chargement des pages suivies...
          </div>
        ) : pagesQuery.isError ? (
          <div className="rounded-lg border border-rose-500/40 bg-rose-950/30 p-2 text-xs text-rose-200">
            Erreur chargement pages : {(pagesQuery.error as Error)?.message}
          </div>
        ) : pages.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-700 bg-slate-950/60 p-4 text-center text-xs text-slate-400 space-y-1">
            <div>Aucune page publique Facebook suivie pour l&apos;instant.</div>
            <div className="text-[11px] text-slate-500">
              Exemple : saisissez <code className="text-blue-300">PresidenceDjibouti</code>, <code className="text-blue-300">LaNationDj</code> ou l&apos;URL de n&apos;importe quelle page publique ci-dessus.
            </div>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
            {pages.map((pg) => {
              const isSelected = selectedPageId === pg.id;
              const cleanHome = getCleanArticleUrl(pg.page_url);
              return (
                <div
                  key={pg.id}
                  className={`rounded-xl border p-3 space-y-2 transition-colors ${
                    isSelected
                      ? "border-blue-500/70 bg-blue-950/25"
                      : "border-slate-800 bg-slate-950/80 hover:border-slate-700"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <button
                      type="button"
                      onClick={() => patchSocmint({ fbSelectedPageId: isSelected ? null : pg.id })}
                      className="flex items-start gap-2.5 min-w-0 flex-1 text-left"
                    >
                      {pg.avatar_url ? (
                        <img
                          src={`/api/media/proxy?url=${encodeURIComponent(pg.avatar_url)}`}
                          alt={pg.display_name}
                          onError={(e) => { (e.currentTarget as HTMLImageElement).style.display = "none"; }}
                          className="h-10 w-10 rounded-full object-cover border border-blue-500/40 shrink-0 bg-slate-900"
                        />
                      ) : (
                        <div className="h-10 w-10 rounded-full bg-blue-950/60 border border-blue-500/30 flex items-center justify-center text-blue-300 shrink-0 font-bold text-xs">
                          FB
                        </div>
                      )}
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <span className="text-xs font-extrabold text-white truncate">{pg.display_name || pg.page_handle}</span>
                          <span
                            className={`rounded px-1.5 py-0.2 text-[9.5px] font-bold ${
                              !pg.is_active
                                ? "bg-slate-800 text-slate-400"
                                : pg.last_status === "ok"
                                  ? "bg-emerald-600/25 text-emerald-200"
                                  : "bg-amber-600/25 text-amber-200"
                            }`}
                          >
                            {!pg.is_active ? "Pause" : pg.last_status === "ok" ? "Actif" : pg.last_status}
                          </span>
                        </div>
                        <div className="text-[10.5px] text-slate-400 truncate">
                          @{pg.page_handle} {pg.followers_label ? `· ${pg.followers_label}` : ""}
                        </div>
                        <div className="text-[10px] text-slate-500 mt-0.5">
                          <strong className="text-blue-300">{pg.posts_count}</strong> post(s) archivé(s) ·{" "}
                          {pg.last_polled_at ? `MàJ ${formatRelativeTime(pg.last_polled_at)}` : "En attente"}
                        </div>
                      </div>
                    </button>

                    {confirmDeleteId === pg.id ? (
                      <div className="flex items-center gap-1 shrink-0">
                        <button
                          type="button"
                          disabled={deleteMut.isPending}
                          onClick={() => deleteMut.mutate(pg.id)}
                          className="rounded bg-rose-600 px-1.5 py-0.5 text-[10px] font-bold text-white"
                        >
                          Oui
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteId(null)}
                          className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300"
                        >
                          Non
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setConfirmDeleteId(pg.id)}
                        aria-label={`Supprimer ${pg.display_name}`}
                        className="p-1 text-slate-500 hover:text-rose-400 shrink-0"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>

                  {pg.last_error && (
                    <div className="rounded bg-amber-950/40 border border-amber-500/30 px-2 py-1 text-[10px] text-amber-200 flex items-center gap-1">
                      <AlertTriangle className="h-3 w-3 shrink-0" /> <span className="truncate">{pg.last_error}</span>
                    </div>
                  )}

                  <div className="flex flex-wrap items-center gap-1.5 pt-1 border-t border-slate-800/80">
                    <button
                      type="button"
                      disabled={pollingPageId === pg.id}
                      onClick={() => pollOneMut.mutate(pg.id)}
                      className="inline-flex items-center gap-1 rounded bg-blue-600/85 px-2 py-0.5 text-[10px] font-bold text-white hover:bg-blue-500 disabled:opacity-50"
                    >
                      <RefreshCw className={`h-2.5 w-2.5 ${pollingPageId === pg.id ? "animate-spin" : ""}`} /> Actualiser
                    </button>
                    <button
                      type="button"
                      onClick={() => toggleMut.mutate({ id: pg.id, patch: { is_active: !pg.is_active } })}
                      className="inline-flex items-center gap-1 rounded bg-slate-800 px-2 py-0.5 text-[10px] font-semibold text-slate-200 hover:bg-slate-700"
                    >
                      {pg.is_active ? <Pause className="h-2.5 w-2.5" /> : <Play className="h-2.5 w-2.5" />}
                      {pg.is_active ? "Pause" : "Reprendre"}
                    </button>
                    {pg.avatar_url && (
                      <button
                        type="button"
                        onClick={() => onPivotAvatarUrl(pg.avatar_url, `fb:${pg.display_name || pg.page_handle}`)}
                        className="inline-flex items-center gap-1 rounded bg-amber-600/80 px-2 py-0.5 text-[10px] font-bold text-white hover:bg-amber-500"
                      >
                        <ScanFace className="h-2.5 w-2.5" /> Avatar
                      </button>
                    )}
                    {cleanHome !== "#" && (
                      <a
                        href={cleanHome}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 rounded bg-slate-900 border border-slate-700 px-2 py-0.5 text-[10px] text-slate-300 hover:text-white"
                      >
                        Page <ExternalLink className="h-2.5 w-2.5" />
                      </a>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Fil des Publications Facebook Collectées */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/85 p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h4 className="text-xs font-extrabold uppercase tracking-wider text-white">
              Publications Capturées {selectedPage ? `— ${selectedPage.display_name}` : "(Toutes les pages)"} ({posts.length})
            </h4>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              <input
                type="search"
                value={searchQuery}
                onChange={(e) => patchSocmint({ fbSearchQuery: e.target.value })}
                placeholder="Filtrer les publications..."
                className="rounded-lg border border-slate-700 bg-slate-950 py-1 pl-8 pr-2.5 text-xs text-white placeholder:text-slate-500 w-52"
              />
            </div>
            {feed && feed.stylometry_corpus_sample.length >= 30 && (
              <>
                <button
                  type="button"
                  onClick={() =>
                    onSendTextToStylometry(
                      feed.stylometry_corpus_sample,
                      selectedPage ? `FB:${selectedPage.display_name}` : "Pages Facebook"
                    )
                  }
                  className="inline-flex items-center gap-1 rounded-lg bg-violet-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-violet-500"
                >
                  <Fingerprint className="h-3 w-3" /> Stylométrie
                </button>
                <button
                  type="button"
                  onClick={() =>
                    onSendTextToThread(
                      posts.map((p) => `${p.author_name || p.page_display_name || "Page"} : ${p.text_content}`).join("\n"),
                      "facebook"
                    )
                  }
                  className="inline-flex items-center gap-1 rounded-lg bg-amber-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-amber-500"
                >
                  <MessageSquare className="h-3 w-3" /> Analyser Fil
                </button>
              </>
            )}
          </div>
        </div>

        {feed?.chronobiology && (
          <div className="rounded-lg border border-cyan-500/30 bg-slate-950/75 p-3 space-y-1.5">
            <div className="text-[11px] font-extrabold text-cyan-300">
              Chronobiologie Automatique de la Page ({feed.chronobiology.profile_a.total_events} publications)
            </div>
            <ChronoHeatmapGrid profile={feed.chronobiology.profile_a} />
          </div>
        )}

        {postsQuery.isLoading ? (
          <div className="flex items-center gap-2 text-xs text-slate-400 py-4">
            <Loader2 className="h-4 w-4 animate-spin" /> Chargement des publications Facebook...
          </div>
        ) : postsQuery.isError ? (
          <div className="rounded-lg border border-rose-500/40 bg-rose-950/30 p-3 text-xs text-rose-200">
            Erreur chargement publications : {(postsQuery.error as Error)?.message}
          </div>
        ) : posts.length === 0 ? (
          <p className="text-xs text-slate-400 py-2">
            Aucune publication archivée pour cette sélection. Ajoutez une page publique ou cliquez sur « Actualiser » pour collecter ses dernières publications.
          </p>
        ) : (
          <div className="space-y-3">
            {posts.map((post) => {
              const cleanPostUrl = getCleanArticleUrl(post.post_url);
              return (
                <article
                  key={post.id}
                  className="rounded-xl border border-slate-800 bg-slate-950/85 p-3.5 space-y-2.5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 min-w-0">
                      {post.page_avatar_url && (
                        <img
                          src={`/api/media/proxy?url=${encodeURIComponent(post.page_avatar_url)}`}
                          alt={post.page_display_name || post.author_name}
                          onError={(e) => { (e.currentTarget as HTMLImageElement).style.display = "none"; }}
                          className="h-8 w-8 rounded-full object-cover border border-slate-700 shrink-0"
                        />
                      )}
                      <div className="min-w-0">
                        <div className="text-xs font-extrabold text-white truncate">
                          {post.page_display_name || post.author_name}
                        </div>
                        <div className="text-[10.5px] text-slate-400">
                          {formatRelativeTime(post.published_at)} ·{" "}
                          <span className="font-mono text-[10px] text-slate-500">
                            {post.published_at.slice(0, 16).replace("T", " ")} UTC
                          </span>
                          <span className="ml-1.5 rounded bg-slate-800 px-1.5 py-0.2 text-[9.5px] text-blue-300">
                            {post.source_method === "rss_bridge" ? "RSS" : "Public SSR"}
                          </span>
                        </div>
                      </div>
                    </div>
                    {cleanPostUrl !== "#" && (
                      <a
                        href={cleanPostUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 rounded-lg bg-slate-800 px-2.5 py-1 text-[11px] font-semibold text-slate-200 hover:bg-slate-700 shrink-0"
                      >
                        Voir sur Facebook <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                  </div>

                  {post.text_content && (
                    <p className="text-xs text-slate-100 whitespace-pre-line leading-relaxed">
                      {post.text_content}
                    </p>
                  )}

                  {/* Galerie d'images HD proxifiées OPSEC avec passerelle Vérif Inversée 1-clic */}
                  {post.images.length > 0 && (
                    <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2">
                      {post.images.slice(0, 6).map((imgUrl, idx) => (
                        <div key={idx} className="relative group rounded-lg overflow-hidden border border-slate-800 bg-black">
                          <img
                            src={`/api/media/proxy?url=${encodeURIComponent(imgUrl)}`}
                            alt={`Média ${idx + 1}`}
                            onError={(e) => { (e.currentTarget as HTMLImageElement).parentElement!.style.display = "none"; }}
                            className="w-full max-h-52 object-cover"
                          />
                          <button
                            type="button"
                            onClick={() => onSendImageToVerify(imgUrl)}
                            className="absolute bottom-1.5 right-1.5 inline-flex items-center gap-1 rounded-md bg-cyan-600/90 px-2 py-1 text-[10px] font-bold text-white shadow hover:bg-cyan-500"
                            title="Lancer une recherche inversée TinEye / Yandex / Google Lens"
                          >
                            <ScanSearch className="h-3 w-3" /> Vérif Inversée
                          </button>
                        </div>
                      ))}
                    </div>
                  )}

                  {/* Métriques d'engagement + Entités extraites */}
                  <div className="flex flex-wrap items-center gap-2 pt-1.5 border-t border-slate-800/80 text-[10.5px]">
                    {(post.reactions_count > 0 || post.comments_count > 0 || post.shares_count > 0) && (
                      <div className="flex items-center gap-2.5 text-slate-300 font-mono mr-2">
                        <span className="inline-flex items-center gap-1">
                          <ThumbsUp className="h-3 w-3 text-blue-400" /> {post.reactions_count.toLocaleString()}
                        </span>
                        <span className="inline-flex items-center gap-1">
                          <MessageSquare className="h-3 w-3 text-cyan-400" /> {post.comments_count.toLocaleString()}
                        </span>
                        <span className="inline-flex items-center gap-1">
                          <Share2 className="h-3 w-3 text-emerald-400" /> {post.shares_count.toLocaleString()}
                        </span>
                      </div>
                    )}
                    {post.mentions.map((m, i) => (
                      <button
                        key={`fm-${i}`}
                        type="button"
                        onClick={() => onPivotUsername(m)}
                        className="rounded border border-cyan-500/40 bg-cyan-950/40 px-1.5 py-0.5 text-[10px] text-cyan-200 hover:bg-cyan-900"
                      >
                        Chasser {m}
                      </button>
                    ))}
                    {post.hashtags.slice(0, 8).map((ht, i) => (
                      <span key={`fh-${i}`} className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-amber-200">
                        {ht}
                      </span>
                    ))}
                    {post.phones.map((ph, i) => (
                      <span key={`fp-${i}`} className="rounded border border-emerald-500/40 bg-emerald-950/40 px-1.5 py-0.5 font-mono text-[10px] text-emerald-200">
                        {ph}
                      </span>
                    ))}
                    {post.iocs.slice(0, 4).map((ioc, i) => (
                      <span key={`fi-${i}`} className="rounded border border-rose-500/40 bg-rose-950/40 px-1.5 py-0.5 font-mono text-[10px] text-rose-200">
                        {ioc.ioc_type}: {ioc.value_defanged}
                      </span>
                    ))}
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>

      {/* Note transparente sur la veille passive continue */}
      <div className="rounded-lg border border-blue-500/25 bg-blue-950/15 px-3 py-2 text-[11px] text-blue-200 flex items-center gap-2">
        <CheckCircle2 className="h-4 w-4 shrink-0 text-blue-400" />
        <span>
          Mode 100 % passif sans compte : Meta limite la lecture anonyme aux publications les plus récentes. OpenVeille surveille automatiquement vos pages toutes les <strong>25 minutes</strong> pour accumuler l&apos;historique complet au fil du temps (ou instantanément si vous joignez un flux RSS passerelle optionnel).
        </span>
      </div>
    </div>
  );
}
