import { useState } from "react";
import {
  Activity,
  AlertTriangle,
  Check,
  CheckCheck,
  CheckCircle2,
  ExternalLink,
  FileDiff,
  Fingerprint,
  Globe,
  HardDrive,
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
  ShieldAlert,
  ShieldCheck,
  ThumbsUp,
  Trash2,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import { useSocmintStore } from "../../stores/useSocmintStore";
import type { FacebookPageEvent, FacebookWatchedPage } from "../../types/api";
import { formatRelativeTime, getCleanArticleUrl } from "../../utils/safe";
import { ChronoHeatmapGrid } from "./SocmintForensicsSubpanels";

const EVENT_TYPE_LABELS: Record<string, string> = {
  name_changed: "Changement de nom",
  avatar_changed: "Nouvelle photo de profil",
  bio_changed: "Bio modifiée",
  followers_spike: "Anomalie abonnés",
  post_deleted: "Post supprimé",
  post_restored: "Post réapparu",
  post_edited: "Post modifié",
  page_unavailable: "Page inaccessible",
  page_restored: "Page rétablie",
};

const DELETION_REASON_LABELS: Record<string, string> = {
  permalink_unavailable: "Permalien indisponible sur Facebook",
  permalink_http_404: "HTTP 404 sur permalien Facebook",
  permalink_http_410: "HTTP 410 (supprimé)",
  vanished_from_feed_window: "Disparu du fil public entre deux collectes",
};

function resolveMediaSrc(localPath?: string | null, remoteUrl?: string | null): string {
  if (localPath && localPath.startsWith("/media/")) return localPath;
  if (remoteUrl && remoteUrl.startsWith("http")) {
    return `/api/media/proxy?url=${encodeURIComponent(remoteUrl)}`;
  }
  return "";
}

export function FacebookPagesSubpanel({
  onPivotUsername,
  onPivotAvatarUrl,
  onPivotVaultedAvatar,
  onSendImageToVerify,
  onSendTextToStylometry,
  onSendTextToThread,
}: {
  onPivotUsername: (handle: string) => void;
  onPivotAvatarUrl: (url: string, label: string) => void;
  onPivotVaultedAvatar?: (sha256: string, label: string) => void;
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
  const [checkingDelPageId, setCheckingDelPageId] = useState<number | null>(null);
  const [checkingPostId, setCheckingPostId] = useState<number | null>(null);
  const [postFilterMode, setPostFilterMode] = useState<"all" | "deleted" | "edited">("all");
  const [showAllEvents, setShowAllEvents] = useState(false);
  const [expandedDiffPosts, setExpandedDiffPosts] = useState<Record<number, boolean>>({});

  const pagesQuery = useQuery({
    queryKey: ["socmint-fb-pages"],
    queryFn: () => api.listSocmintFacebookPages(),
  });

  const postsQuery = useQuery({
    queryKey: ["socmint-fb-posts", selectedPageId, searchQuery, postFilterMode],
    queryFn: () =>
      api.listSocmintFacebookPosts({
        page_id: selectedPageId,
        q: searchQuery.trim() || undefined,
        deleted_only: postFilterMode === "deleted" ? true : undefined,
        edited_only: postFilterMode === "edited" ? true : undefined,
        limit: 80,
      }),
  });

  const eventsQuery = useQuery({
    queryKey: ["socmint-fb-events", selectedPageId, showAllEvents],
    queryFn: () =>
      api.listSocmintFacebookEvents({
        page_id: selectedPageId,
        unacknowledged_only: !showAllEvents ? true : undefined,
        limit: 50,
      }),
  });

  const invalidateAll = () => {
    qc.invalidateQueries({ queryKey: ["socmint-fb-pages"] });
    qc.invalidateQueries({ queryKey: ["socmint-fb-posts"] });
    qc.invalidateQueries({ queryKey: ["socmint-fb-events"] });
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
          `Page « ${res.page.display_name} » suivie : ${res.new_posts} nouvelle(s) publication(s) + médias sanctuarisés localement.`,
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
      const driftNote = res.drift_events_created ? ` · ${res.drift_events_created} alerte(s) Drift/Suppression !` : "";
      pushToast(
        `${res.page.display_name} : ${res.new_posts} nouveau(x) post(s), ${res.total_posts} archivé(s)${driftNote}`,
        res.drift_events_created ? "warning" : res.status === "ok" ? "success" : "warning"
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
      const driftNote = res.drift_events ? ` · ${res.drift_events} alerte(s) Identity Drift` : "";
      pushToast(
        `Veille Facebook actualisée : ${res.polled} page(s), ${res.new_posts} nouveau(x) post(s)${driftNote}.`,
        res.drift_events ? "warning" : "success"
      );
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const checkPageDelMut = useMutation({
    mutationFn: (pageId: number) => {
      setCheckingDelPageId(pageId);
      return api.checkSocmintFacebookPageDeletions(pageId, 5);
    },
    onSuccess: (res) => {
      setCheckingDelPageId(null);
      invalidateAll();
      pushToast(
        res.deleted_found > 0
          ? `ALERTE : ${res.deleted_found} publication(s) supprimée(s) détectée(s) sur ${res.checked} vérifiée(s) (preuves conservées localement).`
          : `Contrôle terminé : ${res.checked} publication(s) vérifiée(s), aucune suppression confirmée.`,
        res.deleted_found > 0 ? "warning" : "success"
      );
    },
    onError: (e: Error) => {
      setCheckingDelPageId(null);
      pushToast(e.message, "error");
    },
  });

  const checkPostStatusMut = useMutation({
    mutationFn: (postId: number) => {
      setCheckingPostId(postId);
      return api.checkSocmintFacebookPostStatus(postId);
    },
    onSuccess: (res) => {
      setCheckingPostId(null);
      invalidateAll();
      if (res.verdict === "deleted") {
        pushToast("SUPPRESSION CONFIRMÉE sur Facebook ! La preuve archivée reste intacte en local.", "warning");
      } else if (res.verdict === "online") {
        pushToast("Publication confirmée toujours en ligne sur Facebook.", "success");
      } else {
        pushToast(`Contrôle non conclusif (${res.reason}) — aucun faux positif généré.`, "info");
      }
    },
    onError: (e: Error) => {
      setCheckingPostId(null);
      pushToast(e.message, "error");
    },
  });

  const ackEventMut = useMutation({
    mutationFn: (eventId: number) => api.ackSocmintFacebookEvent(eventId),
    onSuccess: () => invalidateAll(),
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const ackAllEventsMut = useMutation({
    mutationFn: () => api.ackAllSocmintFacebookEvents(selectedPageId),
    onSuccess: (res) => {
      invalidateAll();
      pushToast(`${res.acknowledged} alerte(s) Identity Drift acquittée(s).`, "info");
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
  const stats = feed?.stats;
  const eventsData = eventsQuery.data;
  const events: FacebookPageEvent[] = eventsData?.events || [];
  const unackCount = eventsData?.unacknowledged_count ?? stats?.unacknowledged_events_count ?? 0;

  const triggerAvatarAutopsy = (sha256: string | undefined, fallbackUrl: string, label: string) => {
    if (sha256 && onPivotVaultedAvatar) {
      onPivotVaultedAvatar(sha256, label);
    } else if (fallbackUrl) {
      onPivotAvatarUrl(fallbackUrl, label);
    }
  };

  return (
    <div className="space-y-4">
      {/* Formulaire d'ajout d'une page publique Facebook + KPIs Forensiques V9.5 */}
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
              Suivi de Pages Publiques Facebook — Coffre Médias SHA-256 &amp; Identity Drift (0 Compte)
            </h3>
            <p className="text-[11px] text-slate-400 mt-0.5">
              Collecte passive toutes les <strong>25 min</strong>, <strong>sanctuarisation locale</strong> des avatars &amp; photos (immunité à l&apos;expiration <code>oe=</code> Meta) et <strong>détection des mutations de profil, éditions et suppressions</strong>.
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

        {/* Bandeau KPIs Coffre Médias & Identity Drift */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
          <div className="rounded-lg border border-emerald-500/30 bg-emerald-950/20 px-2.5 py-1.5 flex items-center gap-2">
            <HardDrive className="h-4 w-4 text-emerald-400 shrink-0" />
            <div className="min-w-0">
              <div className="text-[10px] text-emerald-300/80 uppercase font-bold">Coffre Local SHA-256</div>
              <div className="text-xs font-extrabold text-white">{stats?.vaulted_media_count ?? 0} média(s)</div>
            </div>
          </div>
          <div className={`rounded-lg border px-2.5 py-1.5 flex items-center gap-2 ${unackCount > 0 ? "border-amber-500/50 bg-amber-950/30" : "border-slate-800 bg-slate-950/60"}`}>
            <Activity className={`h-4 w-4 shrink-0 ${unackCount > 0 ? "text-amber-400" : "text-slate-500"}`} />
            <div className="min-w-0">
              <div className="text-[10px] text-slate-400 uppercase font-bold">Alertes Identity Drift</div>
              <div className={`text-xs font-extrabold ${unackCount > 0 ? "text-amber-200" : "text-slate-200"}`}>{unackCount} non lue(s)</div>
            </div>
          </div>
          <div className={`rounded-lg border px-2.5 py-1.5 flex items-center gap-2 ${(stats?.deleted_posts_count ?? 0) > 0 ? "border-rose-500/50 bg-rose-950/30" : "border-slate-800 bg-slate-950/60"}`}>
            <ShieldAlert className={`h-4 w-4 shrink-0 ${(stats?.deleted_posts_count ?? 0) > 0 ? "text-rose-400" : "text-slate-500"}`} />
            <div className="min-w-0">
              <div className="text-[10px] text-slate-400 uppercase font-bold">Posts Supprimés</div>
              <div className={`text-xs font-extrabold ${(stats?.deleted_posts_count ?? 0) > 0 ? "text-rose-200" : "text-slate-200"}`}>
                {stats?.deleted_posts_count ?? 0} conservé(s)
              </div>
            </div>
          </div>
          <div className={`rounded-lg border px-2.5 py-1.5 flex items-center gap-2 ${(stats?.edited_posts_count ?? 0) > 0 ? "border-cyan-500/40 bg-cyan-950/25" : "border-slate-800 bg-slate-950/60"}`}>
            <FileDiff className={`h-4 w-4 shrink-0 ${(stats?.edited_posts_count ?? 0) > 0 ? "text-cyan-400" : "text-slate-500"}`} />
            <div className="min-w-0">
              <div className="text-[10px] text-slate-400 uppercase font-bold">Posts Modifiés</div>
              <div className="text-xs font-extrabold text-slate-200">{stats?.edited_posts_count ?? 0} diff(s)</div>
            </div>
          </div>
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
            <span>Afficher aussi les publications sur le <strong>Desk Principal</strong> (Auto-FR, FTS5, Dossiers)</span>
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

      {/* Journal Identity Drift & Suppressions Détectées */}
      {(events.length > 0 || showAllEvents) && (
        <div className="rounded-xl border border-amber-500/40 bg-slate-900/90 p-3.5 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Activity className="h-4 w-4 text-amber-400" />
              <h4 className="text-xs font-extrabold uppercase tracking-wider text-amber-200">
                Journal Identity Drift &amp; Suppressions ({events.length})
              </h4>
              {unackCount > 0 && (
                <span className="rounded-full bg-rose-600/80 px-2 py-0.5 text-[10px] font-bold text-white">
                  {unackCount} nouvelle(s)
                </span>
              )}
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setShowAllEvents((v) => !v)}
                className="rounded border border-slate-700 bg-slate-950 px-2 py-0.5 text-[10.5px] text-slate-300 hover:text-white"
              >
                {showAllEvents ? "Non lues uniquement" : "Voir l'historique complet"}
              </button>
              {unackCount > 0 && (
                <button
                  type="button"
                  disabled={ackAllEventsMut.isPending}
                  onClick={() => ackAllEventsMut.mutate()}
                  className="inline-flex items-center gap-1 rounded bg-emerald-700/80 px-2 py-0.5 text-[10.5px] font-bold text-white hover:bg-emerald-600"
                >
                  <CheckCheck className="h-3 w-3" /> Tout acquitter
                </button>
              )}
            </div>
          </div>

          {events.length === 0 ? (
            <p className="text-[11px] text-slate-400">Aucune mutation ou suppression enregistrée pour cette sélection.</p>
          ) : (
            <div className="space-y-2 max-h-80 overflow-y-auto pr-1">
              {events.map((ev) => {
                const isHigh = ev.severity === "high";
                const isMed = ev.severity === "medium";
                const oldSha = typeof ev.meta?.old_sha256 === "string" ? ev.meta.old_sha256 : "";
                const newSha = typeof ev.meta?.new_sha256 === "string" ? ev.meta.new_sha256 : "";
                const hamDist = typeof ev.meta?.hamming_distance === "number" ? ev.meta.hamming_distance : null;
                return (
                  <div
                    key={ev.id}
                    className={`rounded-lg border p-2.5 space-y-1.5 ${
                      ev.acknowledged
                        ? "border-slate-800 bg-slate-950/60 opacity-75"
                        : isHigh
                          ? "border-rose-500/50 bg-rose-950/25"
                          : isMed
                            ? "border-amber-500/45 bg-amber-950/20"
                            : "border-cyan-500/35 bg-cyan-950/15"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                        <span
                          className={`rounded px-1.5 py-0.5 text-[9.5px] font-extrabold uppercase ${
                            isHigh
                              ? "bg-rose-600 text-white"
                              : isMed
                                ? "bg-amber-600 text-white"
                                : "bg-cyan-700 text-white"
                          }`}
                        >
                          {EVENT_TYPE_LABELS[ev.event_type] || ev.event_type}
                        </span>
                        <span className="font-bold text-white">{ev.page_display_name || ev.page_handle}</span>
                        <span className="text-slate-400">· {formatRelativeTime(ev.detected_at)}</span>
                      </div>
                      {!ev.acknowledged && (
                        <button
                          type="button"
                          onClick={() => ackEventMut.mutate(ev.id)}
                          className="inline-flex items-center gap-1 rounded bg-slate-800 px-2 py-0.5 text-[10px] font-semibold text-slate-200 hover:bg-emerald-700 hover:text-white"
                        >
                          <Check className="h-2.5 w-2.5" /> Acquitter
                        </button>
                      )}
                    </div>

                    <div className="text-[11.5px] font-semibold text-slate-100">{ev.title}</div>

                    {/* Comparaison visuelle Avant/Après pour changement d'avatar (images locales immuables) */}
                    {ev.event_type === "avatar_changed" && (ev.old_value || ev.new_value) && (
                      <div className="flex flex-wrap items-center gap-3 pt-1">
                        {ev.old_value && (
                          <div className="flex items-center gap-2 rounded bg-slate-950 border border-rose-500/35 p-1.5">
                            <img
                              src={ev.old_value}
                              alt="Ancien avatar"
                              className="h-12 w-12 rounded object-cover border border-slate-700"
                            />
                            <div className="text-[10px] space-y-1">
                              <div className="font-bold text-rose-300">Ancien avatar</div>
                              {oldSha && onPivotVaultedAvatar && (
                                <button
                                  type="button"
                                  onClick={() => onPivotVaultedAvatar(oldSha, `ancien-avatar:${ev.page_handle}`)}
                                  className="inline-flex items-center gap-1 rounded bg-amber-600/80 px-1.5 py-0.5 text-[9.5px] font-bold text-white hover:bg-amber-500"
                                >
                                  <ScanFace className="h-2.5 w-2.5" /> Autopsie
                                </button>
                              )}
                            </div>
                          </div>
                        )}
                        <span className="text-xs font-bold text-amber-300">
                          → {hamDist !== null ? `(dHash Δ=${hamDist}/64)` : ""} →
                        </span>
                        {ev.new_value && (
                          <div className="flex items-center gap-2 rounded bg-slate-950 border border-emerald-500/35 p-1.5">
                            <img
                              src={ev.new_value}
                              alt="Nouvel avatar"
                              className="h-12 w-12 rounded object-cover border border-slate-700"
                            />
                            <div className="text-[10px] space-y-1">
                              <div className="font-bold text-emerald-300">Nouvel avatar</div>
                              {newSha && onPivotVaultedAvatar && (
                                <button
                                  type="button"
                                  onClick={() => onPivotVaultedAvatar(newSha, `nouvel-avatar:${ev.page_handle}`)}
                                  className="inline-flex items-center gap-1 rounded bg-amber-600/80 px-1.5 py-0.5 text-[9.5px] font-bold text-white hover:bg-amber-500"
                                >
                                  <ScanFace className="h-2.5 w-2.5" /> Autopsie
                                </button>
                              )}
                            </div>
                          </div>
                        )}
                      </div>
                    )}

                    {/* Diff texte Avant/Après pour nom, bio, ou post modifié */}
                    {(ev.event_type === "name_changed" || ev.event_type === "bio_changed" || ev.event_type === "post_edited") && (
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-2 pt-1 text-[10.5px]">
                        <div className="rounded border border-rose-500/30 bg-rose-950/20 p-2">
                          <div className="text-[9.5px] font-extrabold uppercase text-rose-300 mb-0.5">Avant (Archive)</div>
                          <div className="text-rose-100/90 line-through whitespace-pre-line break-words">{ev.old_value}</div>
                        </div>
                        <div className="rounded border border-emerald-500/30 bg-emerald-950/20 p-2">
                          <div className="text-[9.5px] font-extrabold uppercase text-emerald-300 mb-0.5">Après</div>
                          <div className="text-emerald-100 whitespace-pre-line break-words">{ev.new_value}</div>
                        </div>
                      </div>
                    )}

                    {ev.event_type === "post_deleted" && ev.old_value && (
                      <div className="rounded border border-rose-500/30 bg-slate-950/80 px-2.5 py-1.5 text-[10.5px] text-slate-200">
                        <span className="font-bold text-rose-300">Preuve archivée : </span>
                        {ev.old_value}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Liste des Pages Suivies */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-3.5 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <span className="text-xs font-extrabold uppercase tracking-wider text-slate-300">
              Pages Facebook Suivies ({pages.length})
            </span>
            {!showAllEvents && events.length === 0 && (
              <button
                type="button"
                onClick={() => setShowAllEvents(true)}
                className="text-[10.5px] text-amber-300/80 hover:text-amber-200 hover:underline"
              >
                Historique Identity Drift
              </button>
            )}
          </div>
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
              const avatarSrc = resolveMediaSrc(pg.avatar_local_path, pg.avatar_url);
              const isAvatarVaulted = Boolean(pg.avatar_local_path && pg.avatar_sha256);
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
                      {avatarSrc ? (
                        <div className="relative shrink-0">
                          <img
                            src={avatarSrc}
                            alt={pg.display_name}
                            onError={(e) => { (e.currentTarget as HTMLImageElement).style.display = "none"; }}
                            className="h-10 w-10 rounded-full object-cover border border-blue-500/40 bg-slate-900"
                          />
                          {isAvatarVaulted && (
                            <span
                              title={`Avatar sanctuarisé localement (SHA-256: ${pg.avatar_sha256?.slice(0, 12)}…)`}
                              className="absolute -bottom-0.5 -right-0.5 rounded-full bg-emerald-600 p-0.5 text-white shadow"
                            >
                              <ShieldCheck className="h-2.5 w-2.5" />
                            </span>
                          )}
                        </div>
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
                          {(pg.drift_events_count ?? 0) > 0 && (
                            <span className="rounded bg-amber-600/80 px-1.5 py-0.2 text-[9.5px] font-bold text-white">
                              {pg.drift_events_count} drift
                            </span>
                          )}
                          {(pg.deleted_posts_count ?? 0) > 0 && (
                            <span className="rounded bg-rose-600/80 px-1.5 py-0.2 text-[9.5px] font-bold text-white">
                              {pg.deleted_posts_count} suppr.
                            </span>
                          )}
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
                    {pg.posts_count > 0 && (
                      <button
                        type="button"
                        disabled={checkingDelPageId === pg.id}
                        onClick={() => checkPageDelMut.mutate(pg.id)}
                        title="Vérifier si les publications archivées récentes sont toujours en ligne ou ont été supprimées"
                        className="inline-flex items-center gap-1 rounded bg-rose-950/70 border border-rose-500/40 px-2 py-0.5 text-[10px] font-bold text-rose-200 hover:bg-rose-900/60 disabled:opacity-50"
                      >
                        {checkingDelPageId === pg.id ? (
                          <Loader2 className="h-2.5 w-2.5 animate-spin" />
                        ) : (
                          <ShieldAlert className="h-2.5 w-2.5" />
                        )}{" "}
                        Vérif Suppressions
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => toggleMut.mutate({ id: pg.id, patch: { is_active: !pg.is_active } })}
                      className="inline-flex items-center gap-1 rounded bg-slate-800 px-2 py-0.5 text-[10px] font-semibold text-slate-200 hover:bg-slate-700"
                    >
                      {pg.is_active ? <Pause className="h-2.5 w-2.5" /> : <Play className="h-2.5 w-2.5" />}
                      {pg.is_active ? "Pause" : "Reprendre"}
                    </button>
                    {(pg.avatar_sha256 || pg.avatar_url) && (
                      <button
                        type="button"
                        onClick={() =>
                          triggerAvatarAutopsy(pg.avatar_sha256, pg.avatar_url, `fb:${pg.display_name || pg.page_handle}`)
                        }
                        title={pg.avatar_sha256 ? "Autopsie hors-ligne sur copie locale SHA-256" : "Autopsie sur URL distante"}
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
          <div className="flex flex-wrap items-center gap-2">
            <h4 className="text-xs font-extrabold uppercase tracking-wider text-white">
              Publications Capturées {selectedPage ? `— ${selectedPage.display_name}` : "(Toutes les pages)"} ({posts.length})
            </h4>
            <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-0.5 text-[10.5px]">
              <button
                type="button"
                onClick={() => setPostFilterMode("all")}
                className={`rounded-md px-2 py-0.5 font-bold ${
                  postFilterMode === "all" ? "bg-blue-600 text-white" : "text-slate-400 hover:text-white"
                }`}
              >
                Tous
              </button>
              <button
                type="button"
                onClick={() => setPostFilterMode("deleted")}
                className={`rounded-md px-2 py-0.5 font-bold ${
                  postFilterMode === "deleted" ? "bg-rose-600 text-white" : "text-slate-400 hover:text-rose-200"
                }`}
              >
                Supprimés ({stats?.deleted_posts_count ?? 0})
              </button>
              <button
                type="button"
                onClick={() => setPostFilterMode("edited")}
                className={`rounded-md px-2 py-0.5 font-bold ${
                  postFilterMode === "edited" ? "bg-amber-600 text-white" : "text-slate-400 hover:text-amber-200"
                }`}
              >
                Modifiés ({stats?.edited_posts_count ?? 0})
              </button>
            </div>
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
            Aucune publication archivée pour cette sélection.
          </p>
        ) : (
          <div className="space-y-3">
            {posts.map((post) => {
              const cleanPostUrl = getCleanArticleUrl(post.post_url);
              const postAvatarSrc = resolveMediaSrc(post.page_avatar_local_path, post.page_avatar_url);
              const isDeleted = Boolean(post.is_deleted);
              const isEdited = Boolean(post.is_edited);
              const showDiff = Boolean(expandedDiffPosts[post.id]);
              const localImgs = post.local_images || [];
              const hasLocalImgs = localImgs.length > 0;

              return (
                <article
                  key={post.id}
                  className={`rounded-xl border p-3.5 space-y-2.5 ${
                    isDeleted
                      ? "border-rose-500/60 bg-rose-950/15"
                      : isEdited
                        ? "border-amber-500/45 bg-slate-950/90"
                        : "border-slate-800 bg-slate-950/85"
                  }`}
                >
                  {/* Bandeau forensique si publication supprimée sur Facebook */}
                  {isDeleted && (
                    <div className="rounded-lg border border-rose-500/50 bg-rose-950/60 px-3 py-1.5 flex flex-wrap items-center justify-between gap-2 text-[11px] text-rose-100">
                      <span className="inline-flex items-center gap-1.5 font-extrabold uppercase tracking-wide text-rose-200">
                        <ShieldAlert className="h-4 w-4 text-rose-400" />
                        SUPPRIMÉ SUR FACEBOOK — PREUVE CONSERVÉE LOCALEMENT
                      </span>
                      <span className="text-[10px] text-rose-200/80">
                        {DELETION_REASON_LABELS[post.deletion_reason || ""] || post.deletion_reason || "Retiré du fil"}{" "}
                        {post.deleted_detected_at ? `· détecté ${formatRelativeTime(post.deleted_detected_at)}` : ""}
                      </span>
                    </div>
                  )}

                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 min-w-0">
                      {postAvatarSrc && (
                        <img
                          src={postAvatarSrc}
                          alt={post.page_display_name || post.author_name}
                          onError={(e) => { (e.currentTarget as HTMLImageElement).style.display = "none"; }}
                          className="h-8 w-8 rounded-full object-cover border border-slate-700 shrink-0"
                        />
                      )}
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <span className="text-xs font-extrabold text-white truncate">
                            {post.page_display_name || post.author_name}
                          </span>
                          {isEdited && (
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedDiffPosts((prev) => ({ ...prev, [post.id]: !prev[post.id] }))
                              }
                              className="inline-flex items-center gap-1 rounded bg-amber-600/80 px-1.5 py-0.5 text-[9.5px] font-bold text-white hover:bg-amber-500"
                            >
                              <FileDiff className="h-2.5 w-2.5" />
                              Modifié ×{post.edit_count || 1} ({showDiff ? "masquer diff" : "voir original"})
                            </button>
                          )}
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
                    <div className="flex items-center gap-1.5 shrink-0">
                      <button
                        type="button"
                        disabled={checkingPostId === post.id}
                        onClick={() => checkPostStatusMut.mutate(post.id)}
                        title="Vérifier maintenant sur Facebook si cette publication est toujours en ligne ou supprimée"
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-[10.5px] font-semibold text-slate-200 hover:border-blue-500/60 hover:text-white disabled:opacity-50"
                      >
                        {checkingPostId === post.id ? (
                          <Loader2 className="h-3 w-3 animate-spin" />
                        ) : (
                          <ShieldCheck className="h-3 w-3 text-cyan-400" />
                        )}
                        <span>Vérifier en ligne</span>
                      </button>
                      {cleanPostUrl !== "#" && (
                        <a
                          href={cleanPostUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 rounded-lg bg-slate-800 px-2.5 py-1 text-[11px] font-semibold text-slate-200 hover:bg-slate-700"
                        >
                          Facebook <ExternalLink className="h-3 w-3" />
                        </a>
                      )}
                    </div>
                  </div>

                  {/* Diff avant/après si la publication a été modifiée a posteriori */}
                  {isEdited && showDiff && post.original_text_content && (
                    <div className="rounded-lg border border-amber-500/40 bg-amber-950/20 p-2.5 space-y-1 text-[11px]">
                      <div className="text-[10px] font-extrabold uppercase text-amber-300">
                        Texte original capturé avant modification :
                      </div>
                      <p className="text-amber-100/90 whitespace-pre-line leading-relaxed">
                        {post.original_text_content}
                      </p>
                    </div>
                  )}

                  {post.text_content && (
                    <p className="text-xs text-slate-100 whitespace-pre-line leading-relaxed">
                      {post.text_content}
                    </p>
                  )}

                  {/* Galerie d'images : priorité absolue au Coffre Local SHA-256 (anti-expiration oe=) */}
                  {(hasLocalImgs || post.images.length > 0) && (
                    <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2">
                      {hasLocalImgs
                        ? localImgs.slice(0, 6).map((loc, idx) => (
                            <div
                              key={loc.sha256 || idx}
                              className="relative group rounded-lg overflow-hidden border border-emerald-500/35 bg-black"
                            >
                              <img
                                src={loc.local_path}
                                alt={`Média sanctuarisé ${idx + 1}`}
                                onError={(e) => { (e.currentTarget as HTMLImageElement).parentElement!.style.display = "none"; }}
                                className="w-full max-h-52 object-cover"
                              />
                              <span
                                title={`Copie locale immuable · SHA-256: ${loc.sha256} · ${loc.width}×${loc.height}`}
                                className="absolute top-1.5 left-1.5 inline-flex items-center gap-1 rounded bg-emerald-950/90 border border-emerald-500/50 px-1.5 py-0.5 font-mono text-[9.5px] font-bold text-emerald-200"
                              >
                                <ShieldCheck className="h-2.5 w-2.5 text-emerald-400" />
                                Local {loc.sha256.slice(0, 8)}
                              </span>
                              <div className="absolute bottom-1.5 right-1.5 flex items-center gap-1">
                                {onPivotVaultedAvatar && loc.sha256 && (
                                  <button
                                    type="button"
                                    onClick={() =>
                                      onPivotVaultedAvatar(
                                        loc.sha256,
                                        `fb-post:${post.page_handle || post.page_id}#${idx + 1}`
                                      )
                                    }
                                    className="inline-flex items-center gap-1 rounded-md bg-amber-600/90 px-2 py-1 text-[10px] font-bold text-white shadow hover:bg-amber-500"
                                    title="Autopsie forensique hors-ligne (YuNet/FFT/C2PA) sur la copie locale SHA-256"
                                  >
                                    <ScanFace className="h-3 w-3" /> Autopsie
                                  </button>
                                )}
                                {loc.url && (
                                  <button
                                    type="button"
                                    onClick={() => onSendImageToVerify(loc.url)}
                                    className="inline-flex items-center gap-1 rounded-md bg-cyan-600/90 px-2 py-1 text-[10px] font-bold text-white shadow hover:bg-cyan-500"
                                    title="Lancer une recherche inversée TinEye / Yandex / Google Lens"
                                  >
                                    <ScanSearch className="h-3 w-3" /> Inversée
                                  </button>
                                )}
                              </div>
                            </div>
                          ))
                        : post.images.slice(0, 6).map((imgUrl, idx) => (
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

      {/* Note transparente sur le coffre local & la détection d'Identity Drift */}
      <div className="rounded-lg border border-blue-500/25 bg-blue-950/15 px-3 py-2 text-[11px] text-blue-200 flex items-center gap-2">
        <CheckCircle2 className="h-4 w-4 shrink-0 text-blue-400" />
        <span>
          <strong>Sanctuarisation anti-expiration + Identity Drift actifs</strong> : les avatars et photos capturés sont stockés localement par empreinte SHA-256 (<code>/media/fb_vault/</code>) pour survivre à l&apos;expiration des URLs Meta (<code>oe=</code>) et aux suppressions de publications.
        </span>
      </div>
    </div>
  );
}
