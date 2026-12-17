import { Fragment, useState } from "react";
import { AlertTriangle, BookOpenCheck, Clock, Loader2, Radio, Search, ShieldAlert, Sparkles } from "lucide-react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import { formatRelativeTime } from "../../utils/safe";

export function PropagationPanel({ hours }: { hours: number }) {
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const selectArticle = useDeskStore((s) => s.selectArticle);

  const propQuery = useQuery({
    queryKey: ["propagation", Math.max(24, hours)],
    queryFn: () => api.getPropagationAnalysis(Math.max(24, hours)),
  });

  const data = propQuery.data;

  const openArticle = (id: number) => {
    setActiveSection("desk");
    selectArticle(id);
  };

  if (propQuery.isLoading) {
    return <div className="h-64 animate-pulse rounded-2xl bg-slate-900/60" />;
  }

  return (
    <div className="space-y-5">
      {/* Détecteur de campagnes coordonnées / copié-collé */}
      <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 space-y-3">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-xs font-bold uppercase tracking-wider text-rose-300 flex items-center gap-1.5">
            <ShieldAlert className="h-4 w-4" aria-hidden="true" />
            Détection de Campagnes Coordonnées &amp; Copié-Collé ({data?.coordinated_campaigns.length ?? 0})
          </h2>
          <span className="text-[11px] text-slate-400">Similarité ≥ 78 % sur ≥ 2 sources en ≤ 6h</span>
        </div>

        {!data?.coordinated_campaigns.length ? (
          <p className="text-xs text-slate-400 py-3">
            Aucune rafale de copié-collé ou d&apos;amplification coordonnée détectée sur les {Math.max(24, hours)} dernières heures.
          </p>
        ) : (
          <div className="space-y-2.5">
            {data.coordinated_campaigns.map((camp, idx) => (
              <div
                key={idx}
                className={`rounded-xl border p-3 space-y-2 ${
                  camp.severity === "high"
                    ? "border-rose-500/45 bg-rose-950/20"
                    : "border-amber-500/35 bg-amber-950/15"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-bold text-slate-100">{camp.fingerprint_sample}</span>
                  <div className="flex items-center gap-1.5 text-[10px] font-bold">
                    <span className="rounded bg-rose-500/25 px-2 py-0.5 text-rose-200">{camp.similarity_pct} % identique</span>
                    <span className="rounded bg-slate-800 px-2 py-0.5 text-slate-200">
                      {camp.channels_count} sources en {camp.burst_minutes} min
                    </span>
                  </div>
                </div>
                <p className="text-[11px] text-amber-200 flex items-center gap-1">
                  <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  {camp.signal_label}
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {camp.items.map((it) => (
                    <button
                      key={it.id}
                      type="button"
                      onClick={() => openArticle(it.id)}
                      className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-200 hover:border-sky-500"
                    >
                      <strong className="text-sky-300">{it.source_name}</strong> ({formatRelativeTime(it.published_at)})
                    </button>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Chaînes Patient Zéro */}
      <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 space-y-3">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-xs font-bold uppercase tracking-wider text-sky-300 flex items-center gap-1.5">
            <Radio className="h-4 w-4" aria-hidden="true" />
            Chaînes de Propagation « Patient Zéro » ({data?.patient_zero_chains.length ?? 0} événements recoupés)
          </h2>
        </div>

        {!data?.patient_zero_chains.length ? (
          <p className="text-xs text-slate-400 py-3">
            Aucun événement multi-sources récent. Lancez « Recalculer clusters » si besoin.
          </p>
        ) : (
          <div className="space-y-3">
            {data.patient_zero_chains.map((ch) => (
              <div key={ch.cluster_key} className="rounded-xl border border-slate-800 bg-slate-950/80 p-3 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-xs font-bold text-white">{ch.label}</h3>
                  <span className="text-[11px] text-emerald-300 font-semibold">
                    Patient Zéro : {ch.patient_zero_source}
                    {ch.patient_zero_grade ? ` (OTAN ${ch.patient_zero_grade})` : ""} • {ch.sources_count} sources
                  </span>
                </div>
                <ol className="flex flex-wrap items-center gap-2">
                  {ch.chain.map((step, i) => (
                    <li key={step.article_id} className="flex items-center gap-1.5">
                      {i > 0 && <span className="text-slate-600 text-xs">→</span>}
                      <button
                        type="button"
                        onClick={() => openArticle(step.article_id)}
                        className={`rounded-lg border px-2.5 py-1 text-[11px] text-left transition-colors ${
                          step.is_patient_zero
                            ? "border-emerald-500/50 bg-emerald-500/15 text-emerald-200 font-bold"
                            : "border-slate-700 bg-slate-900 text-slate-200 hover:border-sky-500"
                        }`}
                      >
                        <span>{step.source_name}</span>
                        {step.source_grade && <span className="ml-1 text-[10px] opacity-80">[{step.source_grade}]</span>}
                        <span className="ml-1.5 text-[10px] text-slate-400">
                          {step.is_patient_zero ? "T0" : `+${step.delay_minutes}m`}
                        </span>
                      </button>
                    </li>
                  ))}
                </ol>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Tableau réactivité & fiabilité sources */}
      <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 space-y-3">
        <h2 className="text-xs font-bold uppercase tracking-wider text-slate-300 flex items-center gap-1.5">
          <Clock className="h-4 w-4 text-sky-400" aria-hidden="true" />
          Réactivité &amp; Fiabilité des Sources (Patient Zéro)
        </h2>
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left">
            <thead className="text-[11px] text-slate-400 border-b border-slate-800">
              <tr>
                <th className="py-2 pr-3">Source</th>
                <th className="py-2 px-3">Grade OTAN</th>
                <th className="py-2 px-3 text-right">Dépêches</th>
                <th className="py-2 pl-3 text-right">Primo-émetteur (T0)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {(data?.source_ranking || []).map((s) => (
                <tr key={s.source_name} className="text-slate-200">
                  <td className="py-2 pr-3 font-semibold">{s.source_name}</td>
                  <td className="py-2 px-3">
                    {s.reliability_grade ? (
                      <span className="rounded bg-blue-900/80 px-2 py-0.5 text-[10px] font-bold text-blue-200">
                        Source {s.reliability_grade}
                      </span>
                    ) : (
                      <span className="text-slate-500">—</span>
                    )}
                  </td>
                  <td className="py-2 px-3 text-right">{s.articles_count}</td>
                  <td className="py-2 pl-3 text-right font-bold text-emerald-300">{s.patient_zero_hits}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

const PRESET_QUESTIONS = [
  "Quels incidents ou développements concernent Djibouti et le port de Doraleh ?",
  "Quelle est l'évolution sécuritaire en Somalie et autour d'Al-Shabaab ?",
  "Quelles tensions ont été signalées en Mer Rouge et au détroit de Bab el-Mandeb ?",
  "Quels développements récents en Éthiopie (Amhara, Tigré, corridor) ?",
];

/** Rend les références [#123] directement cliquables en React pur (zéro dangerouslySetInnerHTML). */
function CitedText({ text, onOpenArticle }: { text: string; onOpenArticle: (id: number) => void }) {
  const parts = (text || "").split(/(\[#\d+\])/g);
  return (
    <>
      {parts.map((part, idx) => {
        const m = part.match(/^\[#(\d+)\]$/);
        if (m) {
          const artId = Number(m[1]);
          return (
            <button
              key={idx}
              type="button"
              onClick={() => onOpenArticle(artId)}
              title={`Ouvrir la dépêche archivée #${artId}`}
              className="mx-0.5 inline-flex items-center rounded bg-sky-500/20 border border-sky-500/40 px-1.5 py-0.2 font-mono text-[11px] font-bold text-sky-300 hover:bg-sky-500/35 hover:text-white transition-colors"
            >
              #{artId}
            </button>
          );
        }
        return <Fragment key={idx}>{part}</Fragment>;
      })}
    </>
  );
}

export function ArchiveRagPanel() {
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const selectArticle = useDeskStore((s) => s.selectArticle);
  const pushToast = useDeskStore((s) => s.pushToast);

  const [question, setQuestion] = useState("");
  const [days, setDays] = useState(30);

  const ragMut = useMutation({
    mutationFn: (q: string) => api.queryArchiveRag(q, days),
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const submitQuestion = (q: string) => {
    const clean = q.trim();
    if (clean.length < 3) return;
    setQuestion(clean);
    ragMut.mutate(clean);
  };

  const res = ragMut.data;

  return (
    <div className="space-y-5">
      <section className="rounded-2xl border border-sky-500/30 bg-slate-900/80 p-5 space-y-4">
        <div>
          <h2 className="text-sm font-extrabold text-white flex items-center gap-2">
            <BookOpenCheck className="h-4 w-4 text-sky-400" aria-hidden="true" />
            Interroger mes Archives Internes (RAG Souverain)
          </h2>
          <p className="text-xs text-slate-400 mt-0.5">
            Posez une question en français naturel : recherche hybride FTS5 + embeddings locaux (si Ollama actif), réponse strictement sourcée avec liens cliquables <code className="text-sky-300">[#ID]</code>. Fonctionne même 100 % hors-IA.
          </p>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            submitQuestion(question);
          }}
          className="flex flex-wrap gap-2"
        >
          <div className="relative flex-1 min-w-[260px]">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" aria-hidden="true" />
            <input
              type="text"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="Ex: Quels incidents ont perturbé le corridor Éthiopie-Djibouti ces 15 derniers jours ?"
              className="w-full rounded-xl border border-slate-700 bg-slate-950 py-2.5 pl-9 pr-3 text-xs text-white placeholder:text-slate-500 focus:border-sky-500"
            />
          </div>
          <select
            aria-label="Profondeur d'archives RAG"
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
            className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-200"
          >
            <option value={7}>7 derniers jours</option>
            <option value={30}>30 derniers jours</option>
            <option value={90}>90 derniers jours</option>
            <option value={365}>Toute la base</option>
          </select>
          <button
            type="submit"
            disabled={ragMut.isPending || question.trim().length < 3}
            className="inline-flex items-center gap-1.5 rounded-xl bg-sky-600 px-4 py-2 text-xs font-bold text-white hover:bg-sky-500 disabled:opacity-50"
          >
            {ragMut.isPending ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : <Sparkles className="h-4 w-4" aria-hidden="true" />}
            Interroger
          </button>
        </form>

        <div className="flex flex-wrap gap-1.5">
          {PRESET_QUESTIONS.map((pq) => (
            <button
              key={pq}
              type="button"
              onClick={() => submitQuestion(pq)}
              className="rounded-full border border-slate-800 bg-slate-950 px-3 py-1 text-[11px] text-slate-300 hover:border-sky-500 hover:text-sky-200"
            >
              {pq}
            </button>
          ))}
        </div>
      </section>

      {res && (
        <section className="rounded-2xl border border-slate-800 bg-slate-900/80 p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-3">
            <h3 className="text-sm font-bold text-white">Synthèse sourcée — « {res.question} »</h3>
            <span className="rounded-full border border-violet-500/40 bg-violet-500/15 px-2.5 py-0.5 text-[10px] font-bold text-violet-200">
              Mode : {res.mode} ({res.citations.length} source(s))
            </span>
          </div>

          <div className="text-xs leading-6 text-slate-100 whitespace-pre-line">
            <CitedText
              text={res.answer}
              onOpenArticle={(id) => {
                setActiveSection("desk");
                selectArticle(id);
              }}
            />
          </div>

          {res.key_points.length > 0 && (
            <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5 space-y-1.5">
              <h4 className="text-[11px] font-bold uppercase tracking-wider text-sky-300">Points clés sourcés</h4>
              <ul className="list-disc pl-4 space-y-1 text-xs text-slate-200">
                {res.key_points.map((kp, i) => (
                  <li key={i}>
                    <CitedText
                      text={kp}
                      onOpenArticle={(id) => {
                        setActiveSection("desk");
                        selectArticle(id);
                      }}
                    />
                  </li>
                ))}
              </ul>
            </div>
          )}

          {res.citations.length > 0 && (
            <div className="space-y-2">
              <h4 className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
                Dépêches d&apos;archives citées (cliquer pour ouvrir)
              </h4>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                {res.citations.map((cit) => (
                  <button
                    key={cit.id}
                    type="button"
                    onClick={() => {
                      setActiveSection("desk");
                      selectArticle(cit.id);
                    }}
                    className="text-left rounded-xl border border-slate-800 bg-slate-950/80 p-3 hover:border-sky-500 transition-colors"
                  >
                    <div className="flex items-center justify-between gap-2 text-[10px] text-slate-400 mb-1">
                      <span className="font-mono font-bold text-sky-300">[#{cit.id}] {cit.source_name}</span>
                      <span>{formatRelativeTime(cit.published_at)}</span>
                    </div>
                    <p className="text-xs font-bold text-slate-100 line-clamp-2">{cit.title}</p>
                    <p className="text-[11px] text-slate-400 line-clamp-2 mt-1">{cit.snippet}</p>
                  </button>
                ))}
              </div>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
