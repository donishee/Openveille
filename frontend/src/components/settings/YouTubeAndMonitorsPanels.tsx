import { useState } from "react";
import { Eye, FileSearch, Loader2, Play, Plus, RefreshCw, Trash2, Youtube } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import type { FolderItem } from "../../types/api";
import { formatRelativeTime, getCleanArticleUrl } from "../../utils/safe";

export function YouTubePanel({ folders }: { folders: FolderItem[] }) {
  const pushToast = useDeskStore((s) => s.pushToast);
  const qc = useQueryClient();

  const [channel, setChannel] = useState("");
  const [name, setName] = useState("");
  const [category, setCategory] = useState("Djibouti");
  const [folderId, setFolderId] = useState<number | "">("");

  const previewMut = useMutation({
    mutationFn: () => api.previewYouTubeChannel(channel.trim()),
    onSuccess: (res) => {
      if (res.channel_name && !name) setName(res.channel_name);
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const addMut = useMutation({
    mutationFn: () =>
      api.addYouTubeChannel({
        channel: channel.trim(),
        name: name.trim() || undefined,
        category,
        folder_id: folderId === "" ? null : Number(folderId),
      }),
    onSuccess: (res) => {
      setChannel("");
      setName("");
      qc.invalidateQueries({ queryKey: ["sources"] });
      qc.invalidateQueries({ queryKey: ["folders"] });
      pushToast(res.message, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  return (
    <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
      <div>
        <h2 className="text-sm font-extrabold text-white flex items-center gap-2">
          <Youtube className="h-5 w-5 text-rose-500" aria-hidden="true" />
          Collecteur YouTube OSINT (+ Extraction Sous-titres &amp; Auto-FR)
        </h2>
        <p className="text-xs text-slate-400 mt-1">
          Surveillez les chaînes officielles et médias audiovisuels régionaux (RTD, EBC, SNTV, analystes Corne de l&apos;Afrique) via leur flux Atom officiel gratuit, avec extraction automatique des sous-titres et traduction française.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <div className="space-y-1">
          <label htmlFor="yt-channel-input" className="text-[11px] font-semibold text-slate-300">
            @Handle, URL de chaîne ou Channel ID (UC...)
          </label>
          <input
            id="yt-channel-input"
            type="text"
            value={channel}
            onChange={(e) => setChannel(e.target.value)}
            placeholder="Ex: @France24, https://www.youtube.com/@..., ou UC..."
            className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white placeholder:text-slate-500"
          />
        </div>
        <div className="space-y-1">
          <label htmlFor="yt-name-input" className="text-[11px] font-semibold text-slate-300">
            Nom affiché (optionnel, détecté automatiquement)
          </label>
          <input
            id="yt-name-input"
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Ex: RTD Djibouti (YouTube)"
            className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white placeholder:text-slate-500"
          />
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2.5">
        <input
          type="text"
          value={category}
          onChange={(e) => setCategory(e.target.value)}
          placeholder="Catégorie"
          className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-200 w-40"
        />
        <select
          aria-label="Théâtre cible YouTube"
          value={folderId}
          onChange={(e) => setFolderId(e.target.value ? Number(e.target.value) : "")}
          className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-200"
        >
          <option value="">Théâtre (optionnel)</option>
          {folders.map((f) => (
            <option key={f.id} value={f.id}>
              {f.name}
            </option>
          ))}
        </select>

        <button
          type="button"
          onClick={() => previewMut.mutate()}
          disabled={previewMut.isPending || channel.trim().length < 2}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-800 disabled:opacity-50"
        >
          {previewMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" /> : <Play className="h-3.5 w-3.5" aria-hidden="true" />}
          Tester (Aperçu)
        </button>

        <button
          type="button"
          onClick={() => addMut.mutate()}
          disabled={addMut.isPending || channel.trim().length < 2}
          className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-4 py-1.5 text-xs font-bold text-white hover:bg-rose-500 disabled:opacity-50"
        >
          <Plus className="h-3.5 w-3.5" aria-hidden="true" />
          Abonner cette chaîne
        </button>
      </div>

      {previewMut.data && (
        <div className="rounded-xl border border-slate-800 bg-slate-950/90 p-3.5 space-y-2.5">
          <div className="flex items-center justify-between text-xs">
            <strong className="text-emerald-300">
              Chaîne résolue : {previewMut.data.channel_name || previewMut.data.channel_id} ({previewMut.data.count} vidéos)
            </strong>
            <span className="font-mono text-[10px] text-slate-400">{previewMut.data.channel_id}</span>
          </div>
          <ul className="space-y-1.5 text-xs">
            {previewMut.data.items.map((v) => (
              <li key={v.video_id} className="flex items-center justify-between gap-2 border-t border-slate-800/70 pt-1.5">
                <a
                  href={getCleanArticleUrl(v.link)}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-slate-200 hover:text-sky-300 truncate"
                >
                  {v.title}
                </a>
                <span className="text-[10px] text-slate-400 shrink-0">{formatRelativeTime(v.published)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

export function PageMonitorsPanel() {
  const pushToast = useDeskStore((s) => s.pushToast);
  const qc = useQueryClient();

  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [selector, setSelector] = useState("");
  const [category, setCategory] = useState("Djibouti");
  const [monitorType, setMonitorType] = useState<"page_diff" | "pdf_watch">("page_diff");
  const [expandedId, setExpandedId] = useState<number | null>(null);

  const monitorsQuery = useQuery({
    queryKey: ["page-monitors"],
    queryFn: () => api.getPageMonitors(),
  });

  const eventsQuery = useQuery({
    queryKey: ["page-monitor-events", expandedId],
    enabled: expandedId !== null,
    queryFn: () => api.getPageMonitorEvents(expandedId!),
  });

  const createMut = useMutation({
    mutationFn: () =>
      api.createPageMonitor({
        name: name.trim(),
        url: url.trim(),
        css_selector: selector.trim() || undefined,
        category,
        monitor_type: monitorType,
      }),
    onSuccess: (res) => {
      setName("");
      setUrl("");
      setSelector("");
      qc.invalidateQueries({ queryKey: ["page-monitors"] });
      pushToast(res.message, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const checkMut = useMutation({
    mutationFn: (id: number) => api.checkPageMonitor(id),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["page-monitors"] });
      qc.invalidateQueries({ queryKey: ["page-monitor-events"] });
      qc.invalidateQueries({ queryKey: ["articles"] });
      if (!res.ok) {
        pushToast(`Échec contrôle : ${res.error}`, "error");
      } else if (res.changed) {
        pushToast(`Changement détecté ! ${res.ingested_articles || 0} dépêche(s)/PDF ingéré(s).`, "success");
      } else {
        pushToast(`Aucun changement (${res.pdfs_found || 0} PDF repéré(s), ${res.ingested_articles || 0} nouveau(x)).`, "info");
      }
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const toggleMut = useMutation({
    mutationFn: (id: number) => api.togglePageMonitor(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["page-monitors"] }),
  });

  const deleteMut = useMutation({
    mutationFn: (id: number) => api.deletePageMonitor(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["page-monitors"] });
      pushToast("Surveillance supprimée.", "info");
    },
  });

  const monitors = monitorsQuery.data ?? [];

  return (
    <div className="space-y-4">
      <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
        <div>
          <h2 className="text-sm font-extrabold text-white flex items-center gap-2">
            <FileSearch className="h-5 w-5 text-teal-400" aria-hidden="true" />
            Surveillance de Pages Officielles &amp; PDF (Diff Tracker)
          </h2>
          <p className="text-xs text-slate-400 mt-1">
            Détecte automatiquement les modifications silencieuses d&apos;un site institutionnel (ministères, DPFZA, IGAD, ONU) et extrait le texte de tout nouveau document <code className="text-teal-300">.pdf</code> publié vers le flux SDAT.
          </p>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (name.trim().length >= 2 && url.trim().length >= 8) createMut.mutate();
          }}
          className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-2.5"
        >
          <input
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Nom (ex: Communiqués IGAD)"
            className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white placeholder:text-slate-500"
          />
          <input
            type="url"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://... (page web ou URL .pdf)"
            className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white placeholder:text-slate-500"
          />
          <input
            type="text"
            value={selector}
            onChange={(e) => setSelector(e.target.value)}
            placeholder="Sélecteur CSS optionnel (ex: main)"
            className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white placeholder:text-slate-500"
          />
          <div className="flex gap-2">
            <select
              aria-label="Type de surveillance"
              value={monitorType}
              onChange={(e) => setMonitorType(e.target.value as "page_diff" | "pdf_watch")}
              className="flex-1 rounded-xl border border-slate-700 bg-slate-950 px-2.5 py-2 text-xs text-slate-200"
            >
              <option value="page_diff">Diff Page + PDFs liés</option>
              <option value="pdf_watch">Document PDF direct</option>
            </select>
            <button
              type="submit"
              disabled={createMut.isPending}
              className="inline-flex items-center gap-1 rounded-xl bg-teal-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-teal-500 disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              Suivre
            </button>
          </div>
        </form>
      </section>

      <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 space-y-2.5">
        <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">
          Pages &amp; Portails PDF sous surveillance ({monitors.length})
        </h3>
        {monitors.length === 0 ? (
          <p className="text-xs text-slate-400 py-4 text-center">
            Aucune page sous surveillance. Ajoutez une page officielle ou un rapport PDF ci-dessus (contrôle automatique toutes les heures).
          </p>
        ) : (
          <ul className="space-y-2.5">
            {monitors.map((m) => (
              <li key={m.id} className="rounded-xl border border-slate-800 bg-slate-950/85 p-3.5 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-bold text-white">{m.name}</span>
                      <span className="rounded bg-teal-500/20 px-1.5 py-0.5 text-[10px] font-bold text-teal-300">
                        {m.monitor_type === "pdf_watch" ? "PDF Direct" : "Diff + PDFs"}
                      </span>
                      {m.events_count > 0 && (
                        <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-bold text-amber-200">
                          {m.events_count} changement(s)
                        </span>
                      )}
                    </div>
                    <a
                      href={getCleanArticleUrl(m.url)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-[11px] text-sky-400 hover:underline break-all"
                    >
                      {m.url}
                    </a>
                  </div>

                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => checkMut.mutate(m.id)}
                      disabled={checkMut.isPending}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] font-semibold text-slate-200 hover:bg-slate-800"
                    >
                      <RefreshCw className={`h-3 w-3 ${checkMut.isPending ? "animate-spin" : ""}`} aria-hidden="true" />
                      Vérifier
                    </button>
                    <button
                      type="button"
                      onClick={() => setExpandedId(expandedId === m.id ? null : m.id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] font-semibold text-slate-200 hover:bg-slate-800"
                    >
                      <Eye className="h-3 w-3" aria-hidden="true" />
                      Diffs
                    </button>
                    <button
                      type="button"
                      onClick={() => toggleMut.mutate(m.id)}
                      className={`rounded-lg px-2 py-1 text-[11px] font-semibold ${
                        m.is_active ? "bg-emerald-500/20 text-emerald-300" : "bg-slate-800 text-slate-400"
                      }`}
                    >
                      {m.is_active ? "Actif" : "Pause"}
                    </button>
                    <button
                      type="button"
                      onClick={() => deleteMut.mutate(m.id)}
                      aria-label="Supprimer cette surveillance"
                      className="rounded-lg p-1.5 text-slate-500 hover:text-rose-400"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </div>
                </div>

                <div className="text-[11px] text-slate-400 flex flex-wrap gap-3">
                  <span>Dernier contrôle : {m.last_checked_at ? formatRelativeTime(m.last_checked_at) : "En attente"}</span>
                  {m.last_changed_at && <span className="text-amber-300">Dernier changement : {formatRelativeTime(m.last_changed_at)}</span>}
                  {m.last_error && <span className="text-rose-300">Erreur : {m.last_error}</span>}
                </div>

                {expandedId === m.id && (
                  <div className="mt-2 rounded-lg border border-slate-800 bg-slate-900/90 p-3 space-y-2">
                    {!eventsQuery.data?.length ? (
                      <p className="text-[11px] text-slate-400">
                        {m.last_diff_summary || "Aucun diff historique enregistré pour l'instant."}
                      </p>
                    ) : (
                      eventsQuery.data.map((ev) => (
                        <div key={ev.id} className="space-y-1 border-b border-slate-800 pb-2 last:border-b-0">
                          <div className="text-[10px] font-semibold text-amber-300">{formatRelativeTime(ev.created_at)}</div>
                          <pre className="text-[11px] font-mono text-slate-200 whitespace-pre-wrap overflow-x-auto max-h-48">
                            {ev.diff_text}
                          </pre>
                        </div>
                      ))
                    )}
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
