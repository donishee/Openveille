import { useState } from "react";
import {
  Briefcase,
  Clock,
  FileDown,
  FileText,
  Lock,
  MapPin,
  Pin,
  Plus,
  Printer,
  Search,
  ShieldCheck,
  Sparkles,
  Trash2,
  Unlink,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import { formatRelativeTime } from "../../utils/safe";

const PRIORITY_BADGES: Record<string, string> = {
  low: "bg-slate-800 text-slate-300",
  normal: "bg-sky-500/20 text-sky-200 border border-sky-500/30",
  high: "bg-amber-500/20 text-amber-200 border border-amber-500/40",
  critical: "bg-rose-500/25 text-rose-200 border border-rose-500/50",
};

const STATUS_LABELS: Record<string, string> = {
  open: "Actif",
  monitoring: "Surveillance",
  closed: "Clôturé",
};

export function CasesView() {
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const selectArticle = useDeskStore((s) => s.selectArticle);
  const openEntityDossier = useDeskStore((s) => s.openEntityDossier);
  const pushToast = useDeskStore((s) => s.pushToast);

  const [statusFilter, setStatusFilter] = useState("");
  const [selectedCaseId, setSelectedCaseId] = useState<number | null>(null);
  const [newTitle, setNewTitle] = useState("");
  const [newTheater, setNewTheater] = useState("Djibouti");
  const [newPriority, setNewPriority] = useState<"low" | "normal" | "high" | "critical">("high");
  const [noteInput, setNoteInput] = useState("");
  const [summaryDraft, setSummaryDraft] = useState<string | null>(null);
  const [pinSearch, setPinSearch] = useState("");

  const qc = useQueryClient();

  const casesQuery = useQuery({
    queryKey: ["cases", statusFilter],
    queryFn: () => api.getCases(statusFilter || undefined),
  });

  const cases = casesQuery.data ?? [];
  const activeId = selectedCaseId ?? cases[0]?.id ?? null;

  const detailQuery = useQuery({
    queryKey: ["case-detail", activeId],
    enabled: activeId !== null,
    queryFn: () => api.getCaseDetail(activeId!),
  });

  const pinSearchQuery = useQuery({
    queryKey: ["case-pin-search", pinSearch],
    enabled: activeId !== null && pinSearch.trim().length >= 2,
    queryFn: ({ signal }) => api.getArticles({ search: pinSearch.trim(), period: "all", limit: 8 }, signal),
  });

  const attachMut = useMutation({
    mutationFn: (artId: number) => api.attachArticleToCase(activeId!, artId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["case-detail", activeId] });
      qc.invalidateQueries({ queryKey: ["cases"] });
      pushToast("Dépêche épinglée et sanctuarisée dans le dossier.", "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const aiSummaryMut = useMutation({
    mutationFn: () => api.generateCaseAiSummary(activeId!),
    onSuccess: (res) => {
      setSummaryDraft(null);
      qc.invalidateQueries({ queryKey: ["case-detail", activeId] });
      pushToast(`Synthèse du dossier générée (mode ${res.mode}).`, "success");
    },
    onError: (e: Error) => pushToast(e.message, "warning"),
  });

  const createMut = useMutation({
    mutationFn: () => api.createCase({ title: newTitle.trim(), theater: newTheater, priority: newPriority }),
    onSuccess: (created) => {
      setNewTitle("");
      setSelectedCaseId(created.id);
      qc.invalidateQueries({ queryKey: ["cases"] });
      pushToast(`Dossier ${created.code_ref} créé.`, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const updateMut = useMutation({
    mutationFn: (payload: Record<string, unknown>) => api.updateCase(activeId!, payload),
    onSuccess: () => {
      setSummaryDraft(null);
      qc.invalidateQueries({ queryKey: ["cases"] });
      qc.invalidateQueries({ queryKey: ["case-detail", activeId] });
      pushToast("Dossier mis à jour.", "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const deleteMut = useMutation({
    mutationFn: (id: number) => api.deleteCase(id),
    onSuccess: () => {
      setSelectedCaseId(null);
      qc.invalidateQueries({ queryKey: ["cases"] });
      pushToast("Dossier supprimé.", "info");
    },
  });

  const addNoteMut = useMutation({
    mutationFn: () => api.addCaseNote(activeId!, noteInput.trim()),
    onSuccess: () => {
      setNoteInput("");
      qc.invalidateQueries({ queryKey: ["case-detail", activeId] });
      qc.invalidateQueries({ queryKey: ["cases"] });
      pushToast("Note datée ajoutée au dossier.", "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const delNoteMut = useMutation({
    mutationFn: (noteId: number) => api.deleteCaseNote(activeId!, noteId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["case-detail", activeId] }),
  });

  const detachMut = useMutation({
    mutationFn: (artId: number) => api.detachArticleFromCase(activeId!, artId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["case-detail", activeId] });
      qc.invalidateQueries({ queryKey: ["cases"] });
      pushToast("Dépêche détachée du dossier.", "info");
    },
  });

  const detail = detailQuery.data;

  return (
    <main className="flex-1 flex flex-col lg:flex-row min-h-0 overflow-hidden bg-slate-950">
      {/* Colonne gauche : Liste & Création de Dossiers */}
      <aside className="w-full lg:w-[340px] shrink-0 border-b lg:border-b-0 lg:border-r border-slate-800 bg-slate-900/60 flex flex-col overflow-hidden">
        <div className="p-3.5 border-b border-slate-800 space-y-2.5">
          <div className="flex items-center justify-between">
            <h1 className="text-sm font-extrabold text-white flex items-center gap-2">
              <Briefcase className="h-4 w-4 text-sky-400" aria-hidden="true" />
              Dossiers d&apos;Enquête SDAT
            </h1>
            <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[11px] font-bold text-slate-300">
              {cases.length}
            </span>
          </div>

          <p className="text-[11px] text-slate-400 leading-relaxed">
            Classeurs permanents multi-semaines : toutes les dépêches épinglées dans un dossier sont{" "}
            <strong className="text-emerald-300">protégées contre la purge</strong>.
          </p>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (newTitle.trim().length >= 2) createMut.mutate();
            }}
            className="space-y-2 rounded-xl border border-slate-800 bg-slate-950/90 p-2.5"
          >
            <input
              type="text"
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
              placeholder="Nouveau dossier (ex: Corridor Addis-Djibouti)..."
              className="w-full rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 text-xs text-white placeholder:text-slate-500"
            />
            <div className="flex items-center gap-1.5">
              <input
                type="text"
                value={newTheater}
                onChange={(e) => setNewTheater(e.target.value)}
                placeholder="Théâtre"
                className="flex-1 rounded-lg border border-slate-800 bg-slate-900 px-2 py-1 text-xs text-slate-200"
              />
              <select
                value={newPriority}
                onChange={(e) => setNewPriority(e.target.value as "low" | "normal" | "high" | "critical")}
                aria-label="Priorité du dossier"
                className="rounded-lg border border-slate-800 bg-slate-900 px-2 py-1 text-xs text-slate-200"
              >
                <option value="low">Faible</option>
                <option value="normal">Normale</option>
                <option value="high">Élevée</option>
                <option value="critical">Critique</option>
              </select>
              <button
                type="submit"
                disabled={createMut.isPending || newTitle.trim().length < 2}
                className="inline-flex items-center gap-1 rounded-lg bg-sky-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
              >
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                Créer
              </button>
            </div>
          </form>

          <div className="flex gap-1">
            {[
              { k: "", l: "Tous" },
              { k: "open", l: "Actifs" },
              { k: "monitoring", l: "Suivi" },
              { k: "closed", l: "Clôturés" },
            ].map((st) => (
              <button
                key={st.k}
                type="button"
                onClick={() => setStatusFilter(st.k)}
                className={`flex-1 rounded-lg py-1 text-[11px] font-semibold ${
                  statusFilter === st.k ? "bg-sky-600 text-white" : "bg-slate-900 text-slate-400 hover:text-white"
                }`}
              >
                {st.l}
              </button>
            ))}
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-2.5 space-y-2">
          {cases.length === 0 ? (
            <p className="text-xs text-slate-400 text-center py-8">
              Aucun dossier créé. Créez votre premier classeur d&apos;enquête ci-dessus, puis épinglez des dépêches depuis le lecteur.
            </p>
          ) : (
            cases.map((c) => {
              const active = c.id === activeId;
              return (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => {
                    setSelectedCaseId(c.id);
                    setSummaryDraft(null);
                  }}
                  className={`w-full text-left rounded-xl border p-3 transition-colors ${
                    active
                      ? "border-sky-500 bg-sky-950/35"
                      : "border-slate-800 bg-slate-950/70 hover:border-slate-700"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 text-[10px] mb-1">
                    <span className="font-mono font-bold text-sky-300">{c.code_ref}</span>
                    <span className={`rounded px-1.5 py-0.5 font-bold uppercase ${PRIORITY_BADGES[c.priority] || PRIORITY_BADGES.normal}`}>
                      {c.priority}
                    </span>
                  </div>
                  <p className="text-xs font-bold text-slate-100 line-clamp-2">{c.title}</p>
                  <div className="mt-2 flex items-center justify-between text-[11px] text-slate-400">
                    <span>{c.theater} • {STATUS_LABELS[c.status] || c.status}</span>
                    <span>{c.articles_count} pièce(s) • {c.notes_count} note(s)</span>
                  </div>
                </button>
              );
            })
          )}
        </div>
      </aside>

      {/* Colonne droite : Détail du Dossier */}
      <section className="flex-1 overflow-y-auto p-5">
        {!detail ? (
          <div className="h-full flex items-center justify-center text-center text-slate-400 text-sm">
            Sélectionnez ou créez un dossier d&apos;enquête pour consulter sa chronologie, ses pièces et exporter une Note de Synthèse.
          </div>
        ) : (
          <div className="max-w-5xl mx-auto space-y-5">
            {/* En-tête Dossier + Exports */}
            <div className="rounded-2xl border border-slate-800 bg-slate-900/80 p-4 space-y-3">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2 text-xs">
                    <span className="rounded bg-sky-500/20 border border-sky-500/40 px-2 py-0.5 font-mono font-bold text-sky-200">
                      {detail.code_ref}
                    </span>
                    <span className="text-slate-400">Référent : <strong className="text-slate-200">{detail.lead_analyst || "Cellule SDAT"}</strong></span>
                    <span className="inline-flex items-center gap-1 text-emerald-300 text-[11px] font-semibold">
                      <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                      Pièces sanctuarisées
                    </span>
                  </div>
                  <h2 className="text-lg font-extrabold text-white mt-1.5">{detail.title}</h2>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <select
                    aria-label="Statut du dossier"
                    value={detail.status}
                    onChange={(e) => updateMut.mutate({ status: e.target.value })}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200"
                  >
                    <option value="open">Actif / En cours</option>
                    <option value="monitoring">Sous surveillance</option>
                    <option value="closed">Clôturé</option>
                  </select>
                  <select
                    aria-label="Priorité du dossier"
                    value={detail.priority}
                    onChange={(e) => updateMut.mutate({ priority: e.target.value })}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200"
                  >
                    <option value="low">Priorité Faible</option>
                    <option value="normal">Priorité Normale</option>
                    <option value="high">Priorité Élevée</option>
                    <option value="critical">Priorité Critique</option>
                  </select>
                  <a
                    href={`/api/cases/${detail.id}/export/html`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-800"
                  >
                    <Printer className="h-3.5 w-3.5" aria-hidden="true" />
                    Aperçu A4 / PDF
                  </a>
                  <a
                    href={`/api/cases/${detail.id}/export/docx`}
                    className="inline-flex items-center gap-1 rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500"
                  >
                    <FileDown className="h-3.5 w-3.5" aria-hidden="true" />
                    Word (.docx)
                  </a>
                  <button
                    type="button"
                    onClick={() => deleteMut.mutate(detail.id)}
                    aria-label="Supprimer le dossier"
                    className="rounded-lg border border-rose-500/40 bg-rose-950/30 p-1.5 text-rose-300 hover:bg-rose-900/50"
                  >
                    <Trash2 className="h-4 w-4" aria-hidden="true" />
                  </button>
                </div>
              </div>

              {/* Synthèse éditable + Synthèse IA / Auto */}
              <div className="space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <label htmlFor="case-summary-textarea" className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
                    Synthèse stratégique du dossier
                  </label>
                  <button
                    type="button"
                    onClick={() => aiSummaryMut.mutate()}
                    disabled={aiSummaryMut.isPending}
                    className="inline-flex items-center gap-1 rounded-lg border border-violet-500/40 bg-violet-500/15 px-2.5 py-1 text-[11px] font-semibold text-violet-200 hover:bg-violet-500/25 disabled:opacity-50"
                  >
                    <Sparkles className={`h-3 w-3 ${aiSummaryMut.isPending ? "animate-spin" : ""}`} aria-hidden="true" />
                    Générer synthèse (IA / Auto)
                  </button>
                </div>
                <textarea
                  id="case-summary-textarea"
                  rows={3}
                  value={summaryDraft !== null ? summaryDraft : detail.summary}
                  onChange={(e) => setSummaryDraft(e.target.value)}
                  placeholder="Enjeux, hypothèses d'enquête, points de vigilance pour le commandement..."
                  className="w-full rounded-xl border border-slate-800 bg-slate-950 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500"
                />
                {summaryDraft !== null && (
                  <div className="flex justify-end">
                    <button
                      type="button"
                      onClick={() => updateMut.mutate({ summary: summaryDraft })}
                      className="rounded-lg bg-emerald-600 px-3 py-1 text-xs font-semibold text-white hover:bg-emerald-500"
                    >
                      Enregistrer la synthèse
                    </button>
                  </div>
                )}
              </div>

              {/* Cibles & Lieux récurrents du dossier */}
              {(detail.top_entities.length > 0 || detail.top_locations.length > 0) && (
                <div className="flex flex-wrap items-center gap-1.5 pt-1">
                  {detail.top_entities.map((e) => (
                    <button
                      key={e.name}
                      type="button"
                      onClick={() => openEntityDossier(e.name)}
                      className="rounded-full border border-slate-700 bg-slate-950 px-2.5 py-0.5 text-[11px] text-slate-200 hover:border-sky-500"
                    >
                      {e.name} <strong className="text-sky-300">({e.count})</strong>
                    </button>
                  ))}
                  {detail.top_locations.map((g) => (
                    <span
                      key={g.name}
                      className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-950/30 px-2.5 py-0.5 text-[11px] text-emerald-200"
                    >
                      <MapPin className="h-3 w-3" aria-hidden="true" />
                      {g.name} ({g.count})
                    </span>
                  ))}
                </div>
              )}
            </div>

            {/* Notes chronologiques d'enquête */}
            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
              <h3 className="text-xs font-bold uppercase tracking-wider text-amber-300 flex items-center gap-1.5">
                <FileText className="h-4 w-4" aria-hidden="true" />
                Journal &amp; Notes datées ({detail.notes.length})
              </h3>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  if (noteInput.trim().length >= 2) addNoteMut.mutate();
                }}
                className="flex gap-2"
              >
                <input
                  type="text"
                  value={noteInput}
                  onChange={(e) => setNoteInput(e.target.value)}
                  placeholder="Ajouter une observation datée, un recoupement terrain ou une hypothèse..."
                  className="flex-1 rounded-xl border border-slate-800 bg-slate-950 px-3 py-2 text-xs text-white placeholder:text-slate-500"
                />
                <button
                  type="submit"
                  disabled={addNoteMut.isPending || noteInput.trim().length < 2}
                  className="rounded-xl bg-amber-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-amber-500 disabled:opacity-50"
                >
                  Consigner
                </button>
              </form>
              {detail.notes.length > 0 && (
                <ul className="space-y-2">
                  {detail.notes.map((n) => (
                    <li key={n.id} className="rounded-xl border border-slate-800 bg-slate-950/80 px-3 py-2 flex items-start justify-between gap-2">
                      <div>
                        <div className="text-[10px] text-slate-400 font-semibold">
                          {n.created_display} • <span className="text-amber-300">{n.author}</span>
                        </div>
                        <p className="text-xs text-slate-200 mt-0.5 whitespace-pre-line">{n.content}</p>
                      </div>
                      <button
                        type="button"
                        onClick={() => delNoteMut.mutate(n.id)}
                        aria-label="Supprimer cette note"
                        className="text-slate-500 hover:text-rose-400 p-1"
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {/* Pièces / Dépêches rattachées + Recherche rapide FTS5 pour épingler sans quitter le dossier */}
            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-bold uppercase tracking-wider text-sky-300">
                  Pièces &amp; Dépêches rattachées ({detail.articles.length})
                </h3>
                <div className="relative w-full sm:w-72">
                  <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" aria-hidden="true" />
                  <input
                    type="search"
                    value={pinSearch}
                    onChange={(e) => setPinSearch(e.target.value)}
                    placeholder="Chercher & épingler une dépêche (FTS5)..."
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 py-1.5 pl-8 pr-2.5 text-xs text-white placeholder:text-slate-500"
                  />
                </div>
              </div>

              {pinSearch.trim().length >= 2 && (
                <div className="rounded-xl border border-sky-500/30 bg-slate-950/90 p-2.5 space-y-1.5">
                  <div className="text-[10px] font-bold uppercase text-sky-300">
                    Résultats rapides ({pinSearchQuery.data?.items.length ?? 0})
                  </div>
                  {(pinSearchQuery.data?.items || []).length === 0 ? (
                    <p className="text-[11px] text-slate-400">Aucune dépêche trouvée pour « {pinSearch} ».</p>
                  ) : (
                    (pinSearchQuery.data?.items || []).map((cand) => {
                      const alreadyPinned = detail.articles.some((a) => a.id === cand.id);
                      return (
                        <div key={cand.id} className="flex items-center justify-between gap-2 text-xs border-t border-slate-800/70 pt-1.5">
                          <span className="truncate text-slate-200">
                            <strong className="text-sky-300">[{cand.source_name}]</strong> {cand.title_fr || cand.title}
                          </span>
                          <button
                            type="button"
                            disabled={alreadyPinned || attachMut.isPending}
                            onClick={() => attachMut.mutate(cand.id)}
                            className="inline-flex items-center gap-1 rounded-md bg-sky-600 px-2 py-0.5 text-[11px] font-semibold text-white hover:bg-sky-500 disabled:opacity-40 shrink-0"
                          >
                            <Pin className="h-3 w-3" aria-hidden="true" />
                            {alreadyPinned ? "Épinglé" : "Épingler"}
                          </button>
                        </div>
                      );
                    })
                  )}
                </div>
              )}
              {detail.articles.length === 0 ? (
                <p className="text-xs text-slate-400">
                  Aucune dépêche épinglée dans ce dossier. Ouvrez une dépêche sur le Desk et cliquez sur « Épingler dans un Dossier ».
                </p>
              ) : (
                <ul className="space-y-2.5">
                  {detail.articles.map((art) => (
                    <li key={art.id} className="rounded-xl border border-slate-800 bg-slate-950/85 p-3 flex items-start justify-between gap-3">
                      <button
                        type="button"
                        onClick={() => {
                          setActiveSection("desk");
                          selectArticle(art.id);
                        }}
                        className="flex-1 text-left group"
                      >
                        <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-400 mb-1">
                          <span className="font-semibold text-sky-300">{art.source_name}</span>
                          <span>•</span>
                          <span>{formatRelativeTime(art.published_at)}</span>
                          {art.reliability_score && (
                            <span className="rounded bg-blue-900/80 px-1.5 py-0.5 text-[10px] font-bold text-blue-200">
                              OTAN {art.reliability_score}
                            </span>
                          )}
                          {art.added_by && <span className="text-[10px] text-slate-500">Épinglé par {art.added_by}</span>}
                        </div>
                        <p className="text-xs font-bold text-slate-100 group-hover:text-sky-300">{art.display_title}</p>
                        <p className="text-[11px] text-slate-400 line-clamp-2 mt-1">{art.excerpt}</p>
                      </button>
                      <button
                        type="button"
                        onClick={() => detachMut.mutate(art.id)}
                        title="Retirer de ce dossier"
                        aria-label="Retirer cette dépêche du dossier"
                        className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-800 hover:text-rose-300"
                      >
                        <Unlink className="h-4 w-4" aria-hidden="true" />
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {/* V7 : Preuves scellées SHA-256 & IOC du dossier */}
            {((detail.evidence_seals && detail.evidence_seals.length > 0) || (detail.iocs && detail.iocs.length > 0)) && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {detail.evidence_seals && detail.evidence_seals.length > 0 && (
                  <div className="rounded-2xl border border-emerald-500/30 bg-emerald-950/15 p-4 space-y-2.5">
                    <h3 className="text-xs font-extrabold uppercase tracking-wider text-emerald-300 flex items-center gap-1.5">
                      <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                      Preuves Scellées SHA-256 ({detail.evidence_seals.length})
                    </h3>
                    <div className="space-y-2">
                      {detail.evidence_seals.map((seal) => (
                        <div
                          key={seal.id}
                          className="rounded-xl border border-emerald-500/25 bg-slate-950/80 p-2.5 flex items-center justify-between gap-2 text-xs"
                        >
                          <div className="min-w-0">
                            <div className="font-mono font-bold text-emerald-200">{seal.seal_code}</div>
                            <div className="text-[11px] text-slate-300 truncate">{seal.title}</div>
                            <div className="font-mono text-[10px] text-slate-500">sha256:{seal.bundle_sha256.slice(0, 18)}…</div>
                          </div>
                          <a
                            href={`/api/evidence/${seal.id}/certificate`}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-emerald-500 shrink-0"
                          >
                            <Printer className="h-3 w-3" aria-hidden="true" />
                            Certificat
                          </a>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {detail.iocs && detail.iocs.length > 0 && (
                  <div className="rounded-2xl border border-cyan-500/30 bg-cyan-950/15 p-4 space-y-2.5">
                    <h3 className="text-xs font-extrabold uppercase tracking-wider text-cyan-300">
                      IOC Liés au Dossier ({detail.iocs.length} — défangés)
                    </h3>
                    <div className="flex flex-wrap gap-1.5">
                      {detail.iocs.slice(0, 24).map((ioc) => (
                        <span
                          key={ioc.id}
                          className="inline-flex items-center gap-1 rounded-md border border-cyan-500/35 bg-slate-950 px-2 py-0.5 font-mono text-[10px] text-cyan-200"
                        >
                          <span className="uppercase text-[9px] text-cyan-400 font-bold">{ioc.ioc_type}</span>
                          {ioc.value_defanged}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* V9.3 : Enquêtes SOCMINT & Anti-Avatar rattachées nativement au Dossier */}
            {detail.socmint_investigations && detail.socmint_investigations.length > 0 && (
              <div className="rounded-2xl border border-violet-500/35 bg-violet-950/15 p-4 space-y-2.5">
                <h3 className="text-xs font-extrabold uppercase tracking-wider text-violet-300 flex items-center gap-1.5">
                  <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                  Enquêtes SOCMINT &amp; Anti-Avatar ({detail.socmint_investigations.length})
                </h3>
                <div className="space-y-2">
                  {detail.socmint_investigations.map((si) => (
                    <div
                      key={si.id}
                      className="rounded-xl border border-violet-500/25 bg-slate-950/80 p-3 flex flex-wrap items-center justify-between gap-2 text-xs"
                    >
                      <div className="min-w-0 flex-1 space-y-0.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="font-mono font-bold text-violet-300">{si.case_code}</span>
                          <span className="rounded bg-violet-500/20 px-1.5 py-0.5 text-[10px] font-bold uppercase text-violet-200">
                            {si.target_kind}
                          </span>
                          <span
                            className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-bold ${
                              si.risk_score >= 55
                                ? "bg-rose-600/30 text-rose-200"
                                : si.risk_score >= 30
                                  ? "bg-amber-600/30 text-amber-200"
                                  : "bg-emerald-600/30 text-emerald-200"
                            }`}
                          >
                            Alerte {si.risk_score}/100
                          </span>
                        </div>
                        <div className="text-xs font-bold text-white truncate">{si.target_handle}</div>
                        <div className="text-[11px] text-slate-300 line-clamp-2">{si.summary}</div>
                        {si.bundle_sha256 && (
                          <div className="font-mono text-[10px] text-slate-500">
                            sha256:{si.bundle_sha256.slice(0, 24)}… · {si.created_display || formatRelativeTime(si.created_at)}
                          </div>
                        )}
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <a
                          href={`/api/socmint/${si.id}/report`}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 rounded-lg bg-violet-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-violet-500"
                        >
                          <Printer className="h-3 w-3" aria-hidden="true" />
                          Rapport A4
                        </a>
                        <a
                          href={`/api/socmint/${si.id}/bundle.json`}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] font-semibold text-slate-200 hover:bg-slate-800"
                        >
                          JSON
                        </a>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* V7 : Timeline chronologique unifiée (dépêches + notes + scellés SHA-256) */}
            {detail.timeline && detail.timeline.length > 0 && (
              <div className="rounded-2xl border border-slate-800 bg-slate-900/80 p-4 space-y-3">
                <h3 className="text-xs font-extrabold uppercase tracking-wider text-sky-300 flex items-center gap-1.5">
                  <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                  Chronologie de l&apos;Enquête ({detail.timeline.length} événement(s))
                </h3>
                <ol className="relative border-l border-slate-700 ml-2 space-y-3 pl-4">
                  {detail.timeline.slice(0, 30).map((ev, idx) => (
                    <li key={`${ev.kind}-${ev.ref_id}-${idx}`} className="relative">
                      <span
                        className={`absolute -left-[21px] top-1 h-2.5 w-2.5 rounded-full ring-4 ring-slate-900 ${
                          ev.kind === "seal"
                            ? "bg-emerald-400"
                            : ev.kind === "socmint"
                              ? "bg-violet-400"
                              : ev.kind === "note"
                                ? "bg-amber-400"
                                : "bg-sky-400"
                        }`}
                      />
                      <div className="flex flex-wrap items-center gap-2 text-[10px] text-slate-400">
                        <span className="font-mono">{ev.display_time || formatRelativeTime(ev.timestamp)}</span>
                        <span
                          className={`rounded px-1.5 py-0.2 font-bold uppercase ${
                            ev.kind === "seal"
                              ? "bg-emerald-500/20 text-emerald-200"
                              : ev.kind === "socmint"
                                ? "bg-violet-500/20 text-violet-200"
                                : ev.kind === "note"
                                  ? "bg-amber-500/20 text-amber-200"
                                  : "bg-sky-500/20 text-sky-200"
                          }`}
                        >
                          {ev.kind === "seal"
                            ? "Scellé SHA-256"
                            : ev.kind === "socmint"
                              ? "SOCMINT"
                              : ev.kind === "note"
                                ? "Note"
                                : "Dépêche"}
                        </span>
                        <span className="text-slate-400">{ev.subtitle}</span>
                      </div>
                      <p className="text-xs font-semibold text-slate-100 mt-0.5">{ev.title}</p>
                    </li>
                  ))}
                </ol>
              </div>
            )}
          </div>
        )}
      </section>
    </main>
  );
}
