import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock,
  ExternalLink,
  Fingerprint,
  Loader2,
  MessageSquare,
  Plus,
  Printer,
  Radio,
  Search,
  Send,
  Sparkles,
  Trash2,
  Users,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import { useSocmintStore } from "../../stores/useSocmintStore";
import type { ChronobiologySingleProfile } from "../../types/api";
import { getCleanArticleUrl } from "../../utils/safe";

const DAYS_FR = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"];

export function ChronoHeatmapGrid({ profile }: { profile: ChronobiologySingleProfile }) {
  const maxVal = Math.max(1, ...profile.heatmap_7x24_utc.flat());
  return (
    <div className="space-y-2">
      <div className="overflow-x-auto">
        <div className="min-w-[540px] space-y-1">
          <div className="grid grid-cols-[40px_repeat(24,minmax(0,1fr))] gap-0.5 text-[9px] font-mono text-slate-500 text-center">
            <span />
            {Array.from({ length: 24 }, (_, h) => (
              <span key={h}>{String(h).padStart(2, "0")}</span>
            ))}
          </div>
          {profile.heatmap_7x24_utc.map((row, dIdx) => (
            <div key={dIdx} className="grid grid-cols-[40px_repeat(24,minmax(0,1fr))] gap-0.5 items-center">
              <span className="text-[10px] font-bold text-slate-400">{DAYS_FR[dIdx]}</span>
              {row.map((val, hIdx) => {
                const intensity = val / maxVal;
                const bg =
                  val === 0
                    ? "bg-slate-900 border-slate-800/70"
                    : intensity > 0.66
                      ? "bg-rose-500 border-rose-400"
                      : intensity > 0.33
                        ? "bg-amber-500/80 border-amber-400/70"
                        : "bg-cyan-600/75 border-cyan-500/60";
                return (
                  <div
                    key={hIdx}
                    title={`${DAYS_FR[dIdx]} ${String(hIdx).padStart(2, "0")}h UTC (${String((hIdx + 3) % 24).padStart(2, "0")}h EAT) : ${val} publication(s)`}
                    className={`h-4 rounded-[3px] border ${bg}`}
                  />
                );
              })}
            </div>
          ))}
        </div>
      </div>
      <div className="flex flex-wrap gap-3 text-[11px] text-slate-300">
        <span>Sommeil centré : <strong className="text-cyan-300">{profile.sleep_window_eat}</strong> ({profile.sleep_window_utc})</span>
        <span>
          Fuseau probable : <strong className={profile.tz_mismatch_alert ? "text-rose-300" : "text-emerald-300"}>{profile.inferred_tz_label}</strong>
          {profile.tz_confidence && <span className="text-slate-400"> (conf. {profile.tz_confidence})</span>}
        </span>
        <span>
          Score Bot : <strong className={profile.bot_score >= 55 ? "text-rose-300" : "text-slate-200"}>{profile.bot_score}/100</strong>
          {profile.diurnal_cv != null && <span className="text-slate-400"> · CV diurne {profile.diurnal_cv}</span>}
        </span>
      </div>
    </div>
  );
}

export function StylometrySubpanel({ onSaved }: { onSaved: () => void }) {
  const pushToast = useDeskStore((s) => s.pushToast);
  const unknownLabel = useSocmintStore((s) => s.styloUnknownLabel);
  const unknownText = useSocmintStore((s) => s.styloUnknownText);
  const candidates = useSocmintStore((s) => s.styloCandidates);
  const result = useSocmintStore((s) => s.styloResult);
  const patchSocmint = useSocmintStore((s) => s.patch);

  const styloMut = useMutation({
    mutationFn: () => {
      const validCands = candidates.filter((c) => c.text.trim().length >= 30);
      if (validCands.length === 0) {
        throw new Error("Renseignez au moins un compte suspect avec au moins 30 caractères de texte.");
      }
      return api.runSocmintStylometry({
        unknown_label: unknownLabel.trim() || "Compte Avatar",
        unknown_text: unknownText.trim(),
        candidates: validCands,
        save_investigation: true,
      });
    },
    onSuccess: (res) => {
      patchSocmint({ styloResult: res });
      onSaved();
      pushToast(`Stylométrie terminée — Meilleure correspondance : ${res.top_match.candidate_name} (${res.top_match.score_pct}%)`, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-violet-500/35 bg-slate-900/80 p-4 space-y-3">
        <div>
          <h3 className="text-xs font-extrabold uppercase tracking-wider text-violet-300 flex items-center gap-1.5">
            <Fingerprint className="h-4 w-4" aria-hidden="true" />
            Stylométrie Forensique Multilingue (Würzburg Cosine Delta + Impostors + N-grammes 2..5 FR/AR/SO/EN)
          </h3>
          <p className="text-[11px] text-slate-400">
            Calibrée sur une baseline neutre de mots-outils FR/AR/SO/EN (robuste même contre 1 seul suspect) avec <strong>intervalle de confiance 95 %</strong>, <strong>score Impostors</strong> et <strong>matrice croisée</strong>.
          </p>
        </div>

        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              value={unknownLabel}
              onChange={(e) => patchSocmint({ styloUnknownLabel: e.target.value })}
              placeholder="Nom du compte avatar anonyme..."
              className="rounded-lg border border-violet-500/40 bg-slate-950 px-3 py-1.5 text-xs font-bold text-white"
            />
            <span className="text-[11px] text-slate-400">Collez 3 à 15 posts/commentaires du compte anonyme :</span>
          </div>
          <textarea
            rows={4}
            value={unknownText}
            onChange={(e) => patchSocmint({ styloUnknownText: e.target.value })}
            placeholder="Collez ici les publications ou commentaires du compte avatar anonyme (FR, Arabe, Anglais, Somali)..."
            className="w-full rounded-lg border border-slate-700 bg-slate-950 p-2.5 text-xs text-white placeholder:text-slate-500"
          />
        </div>

        <div className="space-y-2.5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold text-slate-200">Comptes suspects / témoins à comparer ({candidates.length})</span>
            {candidates.length < 5 && (
              <button
                type="button"
                onClick={() =>
                  patchSocmint({
                    styloCandidates: [...candidates, { name: `Suspect #${candidates.length + 1}`, text: "" }],
                  })
                }
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] text-cyan-300 hover:bg-slate-800"
              >
                <Plus className="h-3 w-3" /> Ajouter un suspect
              </button>
            )}
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {candidates.map((cand, idx) => (
              <div key={idx} className="rounded-lg border border-slate-800 bg-slate-950/80 p-2.5 space-y-2">
                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    value={cand.name}
                    onChange={(e) =>
                      patchSocmint({
                        styloCandidates: candidates.map((c, i) => (i === idx ? { ...c, name: e.target.value } : c)),
                      })
                    }
                    className="flex-1 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs font-bold text-white"
                  />
                  {candidates.length > 1 && (
                    <button
                      type="button"
                      onClick={() =>
                        patchSocmint({ styloCandidates: candidates.filter((_, i) => i !== idx) })
                      }
                      className="p-1 text-slate-500 hover:text-rose-400"
                      aria-label="Retirer ce suspect"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
                <textarea
                  rows={3}
                  value={cand.text}
                  onChange={(e) =>
                    patchSocmint({
                      styloCandidates: candidates.map((c, i) => (i === idx ? { ...c, text: e.target.value } : c)),
                    })
                  }
                  placeholder="Collez les textes connus de ce compte suspect..."
                  className="w-full rounded border border-slate-800 bg-slate-900 p-2 text-xs text-slate-200 placeholder:text-slate-500"
                />
              </div>
            ))}
          </div>
        </div>

        <button
          type="button"
          disabled={styloMut.isPending || unknownText.trim().length < 30}
          onClick={() => styloMut.mutate()}
          className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 px-4 py-2 text-xs font-bold text-white hover:bg-violet-500 disabled:opacity-45"
        >
          {styloMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Fingerprint className="h-3.5 w-3.5" />}
          <span>{styloMut.isPending ? "Calcul empreinte linguistique..." : "Lancer la comparaison stylométrique"}</span>
        </button>
      </div>

      {result && (
        <div className="rounded-xl border border-violet-500/40 bg-slate-900/85 p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="font-extrabold text-white">
              Résultats d&apos;attribution pour <span className="text-violet-300">{result.unknown_label}</span>{" "}
              ({result.unknown_stats.word_count} mots · Guiraud {result.unknown_stats.guiraud_index ?? result.unknown_stats.lexical_richness}
              {result.detected_language ? ` · Langue ${result.detected_language.toUpperCase()}` : ""})
            </div>
            {result.investigation && (
              <a
                href={`/api/socmint/${result.investigation.id}/report`}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-slate-800"
              >
                <Printer className="h-3 w-3" /> Rapport A4
              </a>
            )}
          </div>
          <div className="text-[11px] text-slate-400">{result.confidence_note}</div>

          {/* Tics propres au compte anonyme */}
          {result.unknown_stats.tics.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 text-[10.5px]">
              <span className="text-slate-400 font-semibold">Tics détectés sur l&apos;avatar :</span>
              {result.unknown_stats.tics.map((t, i) => (
                <span key={i} className="rounded border border-cyan-500/35 bg-cyan-950/35 px-2 py-0.5 text-cyan-200">
                  {t}
                </span>
              ))}
            </div>
          )}

          <div className="space-y-2.5">
            {result.rankings.map((r, idx) => (
              <div key={idx} className="rounded-xl border border-slate-800 bg-slate-950/85 p-3 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-xs font-extrabold text-white">
                    #{idx + 1} · {r.candidate_name} <span className="text-[10.5px] font-normal text-slate-400">({r.word_count} mots)</span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    {r.ci_95_low != null && r.ci_95_high != null && (
                      <span className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                        IC95 [{r.ci_95_low}–{r.ci_95_high}%]
                      </span>
                    )}
                    {r.impostor_win_rate_pct != null && (
                      <span className="rounded border border-violet-500/40 bg-violet-950/40 px-1.5 py-0.5 font-mono text-[10px] text-violet-200">
                        Impostors {r.impostor_win_rate_pct}%
                      </span>
                    )}
                    <span
                      className={`rounded-md px-2 py-0.5 font-mono text-xs font-extrabold ${
                        r.score_pct >= 72
                          ? "bg-rose-600 text-white"
                          : r.score_pct >= 52
                            ? "bg-amber-600 text-white"
                            : "bg-slate-800 text-slate-300"
                      }`}
                    >
                      Similitude : {r.score_pct}%
                    </span>
                  </div>
                </div>
                <div className="h-2 rounded-full bg-slate-800 overflow-hidden">
                  <div
                    style={{ width: `${r.score_pct}%` }}
                    className={r.score_pct >= 72 ? "h-full bg-rose-500" : r.score_pct >= 52 ? "h-full bg-amber-500" : "h-full bg-cyan-500"}
                  />
                </div>
                <div className="text-[11px] text-slate-300">{r.verdict}</div>
                <div className="flex flex-wrap gap-2 text-[10.5px] font-mono text-slate-400">
                  <span>N-grammes (2..5): {r.char_ngram_pct}%</span>
                  <span>Cosine Delta: {r.burrows_delta_pct}%</span>
                  <span>Structure: {r.structure_pct}%</span>
                  {r.shared_emojis.length > 0 && <span className="text-amber-200">Emojis partagés : {r.shared_emojis.join(" ")}</span>}
                </div>
                {r.shared_tics.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {r.shared_tics.map((t, ti) => (
                      <span key={ti} className="rounded border border-violet-500/40 bg-violet-950/40 px-2 py-0.5 text-[10px] text-violet-200">
                        ✓ {t}
                      </span>
                    ))}
                  </div>
                )}
                {r.shared_distinctive_words.length > 0 && (
                  <div className="text-[10.5px] text-slate-400">
                    Mots distinctifs communs : <span className="text-cyan-200">{r.shared_distinctive_words.join(", ")}</span>
                  </div>
                )}
              </div>
            ))}
          </div>

          {/* Matrice croisée paire-à-paire */}
          {result.pairwise_matrix && result.pairwise_matrix.length > 0 && (
            <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-3 space-y-1.5">
              <div className="text-[11px] font-extrabold text-cyan-300 uppercase">Matrice Croisée Paire-à-Paire</div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 text-[11px]">
                {result.pairwise_matrix.map((pm, idx) => (
                  <div key={idx} className="flex items-center justify-between gap-2 rounded bg-slate-900 px-2.5 py-1">
                    <span className="text-slate-300 truncate">{pm.account_a} ↔ {pm.account_b}</span>
                    <strong className={pm.score_pct >= 70 ? "text-rose-300 font-mono" : "text-slate-200 font-mono"}>{pm.score_pct}%</strong>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function ChronobiologySubpanel({ onSaved }: { onSaved: () => void }) {
  const pushToast = useDeskStore((s) => s.pushToast);
  const labelA = useSocmintStore((s) => s.chronoLabelA);
  const tsA = useSocmintStore((s) => s.chronoTsA);
  const claimedTz = useSocmintStore((s) => s.chronoClaimedTz);
  const inputTz = useSocmintStore((s) => s.chronoInputTz);
  const labelB = useSocmintStore((s) => s.chronoLabelB);
  const tsB = useSocmintStore((s) => s.chronoTsB);
  const result = useSocmintStore((s) => s.chronoResult);
  const patchSocmint = useSocmintStore((s) => s.patch);

  const chronoMut = useMutation({
    mutationFn: () =>
      api.runSocmintChronobiology({
        label_a: labelA.trim() || "Compte Avatar",
        timestamps_a: tsA,
        claimed_tz_offset: claimedTz,
        input_tz_offset: inputTz,
        label_b: labelB.trim() || "Compte Suspect B",
        timestamps_b: tsB.trim() || undefined,
        save_investigation: true,
      }),
    onSuccess: (res) => {
      patchSocmint({ chronoResult: res });
      onSaved();
      pushToast(res.profile_a.verdict, res.profile_a.tz_mismatch_alert ? "warning" : "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-cyan-500/35 bg-slate-900/80 p-4 space-y-3">
        <div>
          <h3 className="text-xs font-extrabold uppercase tracking-wider text-cyan-300 flex items-center gap-1.5">
            <Clock className="h-4 w-4" aria-hidden="true" />
            Chronobiologie &amp; Inférence du Vrai Fuseau Horaire (Heatmap 24h × 7j + Monte-Carlo)
          </h3>
          <p className="text-[11px] text-slate-400">
            Collez des dates/heures (ISO avec millisecondes <code>.123Z</code>, FR <code>18/12/2026 14:22</code>, WhatsApp <code>18/12/26</code>, AM/PM) : centrage circulaire du sommeil, détection bots diurnes &amp; relais sockpuppet significatifs.
          </p>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 text-xs">
          <input
            type="text"
            value={labelA}
            onChange={(e) => patchSocmint({ chronoLabelA: e.target.value })}
            placeholder="Nom du compte analysé"
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
          />
          <select
            aria-label="Fuseau revendiqué"
            value={claimedTz}
            onChange={(e) => patchSocmint({ chronoClaimedTz: Number(e.target.value) })}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
          >
            <option value={3}>Fuseau revendiqué : Djibouti / Corne (UTC+3)</option>
            <option value={2}>Fuseau revendiqué : Égypte / Soudan (UTC+2)</option>
            <option value={1}>Fuseau revendiqué : France / Europe (UTC+1)</option>
            <option value={0}>Fuseau revendiqué : Londres / UTC+0</option>
            <option value={4}>Fuseau revendiqué : Dubaï / EAU (UTC+4)</option>
            <option value={-5}>Fuseau revendiqué : USA Est (UTC-5)</option>
          </select>
          <select
            aria-label="Fuseau des horodatages collés"
            value={inputTz}
            onChange={(e) => patchSocmint({ chronoInputTz: Number(e.target.value) })}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
          >
            <option value={3}>Dates collées en heure Djibouti (EAT UTC+3)</option>
            <option value={0}>Dates collées en UTC</option>
            <option value={1}>Dates collées en heure Paris (UTC+1)</option>
          </select>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <textarea
            rows={5}
            value={tsA}
            onChange={(e) => patchSocmint({ chronoTsA: e.target.value })}
            placeholder={"Horodatages du Compte Avatar (min 5 dates/heures) :\n2026-12-10 02:15\n2026-12-10 03:40\n2026-12-11 01:55\n..."}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 p-2.5 font-mono text-[11px] text-white placeholder:text-slate-500"
          />
          <div className="space-y-1.5">
            <input
              type="text"
              value={labelB}
              onChange={(e) => patchSocmint({ chronoLabelB: e.target.value })}
              placeholder="Optionnel : nom du 2e compte (corrélation relais)"
              className="w-full rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1 text-xs text-slate-300"
            />
            <textarea
              rows={4}
              value={tsB}
              onChange={(e) => patchSocmint({ chronoTsB: e.target.value })}
              placeholder="Optionnel : horodatages du 2e compte pour tester s'ils sont tenus par le même opérateur (relais <15 min, 0 collision, p-value Monte-Carlo)..."
              className="w-full rounded-lg border border-slate-800 bg-slate-950 p-2 font-mono text-[11px] text-slate-200 placeholder:text-slate-500"
            />
          </div>
        </div>

        <button
          type="button"
          disabled={chronoMut.isPending || tsA.trim().length < 10}
          onClick={() => chronoMut.mutate()}
          className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-4 py-2 text-xs font-bold text-white hover:bg-cyan-500 disabled:opacity-45"
        >
          {chronoMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Activity className="h-3.5 w-3.5" />}
          <span>Analyser le rythme 24h × 7j &amp; Fuseau Réel</span>
        </button>
      </div>

      {result && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/85 p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div
              className={`flex-1 rounded-lg border p-3 text-xs font-bold ${
                result.profile_a.tz_mismatch_alert || result.profile_a.bot_score >= 55
                  ? "border-rose-500/50 bg-rose-950/40 text-rose-100"
                  : "border-emerald-500/40 bg-emerald-950/30 text-emerald-100"
              }`}
            >
              {result.profile_a.verdict}
            </div>
            {result.investigation && (
              <a
                href={`/api/socmint/${result.investigation.id}/report`}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-[11px] font-bold text-white hover:bg-slate-800"
              >
                <Printer className="h-3 w-3" /> Rapport A4
              </a>
            )}
          </div>
          <ChronoHeatmapGrid profile={result.profile_a} />
          {result.profile_a.bot_flags.length > 0 && (
            <div className="space-y-1">
              {result.profile_a.bot_flags.map((bf, i) => (
                <div key={i} className="text-[11px] text-amber-200">⚠ {bf}</div>
              ))}
            </div>
          )}
          {result.comparison_b && (
            <div
              className={`rounded-lg border p-3 text-xs space-y-1.5 ${
                result.comparison_b.sockpuppet_significant
                  ? "border-rose-500/50 bg-rose-950/35 text-rose-100"
                  : "border-cyan-500/40 bg-cyan-950/25 text-cyan-100"
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-extrabold">Corrélation avec {result.comparison_b.label_b} ({result.comparison_b.events_b} événements)</span>
                {result.comparison_b.sockpuppet_significant && (
                  <span className="rounded bg-rose-600 px-2 py-0.5 text-[10px] font-extrabold text-white">RELAIS SIGNIFICATIF</span>
                )}
              </div>
              <div>{result.comparison_b.verdict}</div>
              <div className="flex flex-wrap gap-3 font-mono text-[10.5px] text-slate-300 pt-1">
                <span>Corr. horaire : <strong>{result.comparison_b.rhythm_correlation_pct}%</strong></span>
                <span>Relais &lt;15 min : <strong>{result.comparison_b.rapid_relays_15min}</strong></span>
                <span>Collisions &lt;5 s : <strong>{result.comparison_b.exact_collisions_5s}</strong></span>
                {result.comparison_b.relay_expected_random != null && (
                  <span>Hasard attendu : <strong>{result.comparison_b.relay_expected_random}</strong></span>
                )}
                {result.comparison_b.relay_p_value != null && (
                  <span>p-value : <strong>{result.comparison_b.relay_p_value}</strong></span>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function SocmintNetworksAndCibSubpanel({
  onSaved,
  onPivotUsername,
  onPivotAvatarUrl,
  onSendTextToStylometry,
}: {
  onSaved: () => void;
  onPivotUsername: (handle: string) => void;
  onPivotAvatarUrl: (url: string, label: string) => void;
  onSendTextToStylometry: (text: string, label?: string) => void;
}) {
  const pushToast = useDeskStore((s) => s.pushToast);
  const qc = useQueryClient();

  const tgHandle = useSocmintStore((s) => s.tgHandle);
  const tgMaxPages = useSocmintStore((s) => s.tgMaxPages);
  const tgResult = useSocmintStore((s) => s.tgResult);
  const socialUrl = useSocmintStore((s) => s.socialUrl);
  const urlResult = useSocmintStore((s) => s.urlResult);
  const threadPlatform = useSocmintStore((s) => s.threadPlatform);
  const threadText = useSocmintStore((s) => s.threadText);
  const threadResult = useSocmintStore((s) => s.threadResult);
  const dorkQuery = useSocmintStore((s) => s.dorkQuery);
  const dorkCity = useSocmintStore((s) => s.dorkCity);
  const dorkFrom = useSocmintStore((s) => s.dorkFrom);
  const dorksRes = useSocmintStore((s) => s.dorksRes);
  const patchSocmint = useSocmintStore((s) => s.patch);

  const cibQuery = useQuery({
    queryKey: ["socmint-cib-campaigns"],
    queryFn: () => api.getSocmintCibCampaigns(72, 35),
    staleTime: 60_000,
  });

  const tgMut = useMutation({
    mutationFn: () => api.scanSocmintTelegram(tgHandle.trim(), 3, tgMaxPages),
    onSuccess: (res) => {
      patchSocmint({ tgResult: res });
      onSaved();
      pushToast(`Canal Telegram @${res.handle} analysé (${res.posts_analyzed} posts sur ${res.pages_fetched ?? 1} page(s)).`, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const urlMut = useMutation({
    mutationFn: () => api.profileSocmintUrl(socialUrl.trim()),
    onSuccess: (res) => {
      patchSocmint({
        urlResult: res,
        ...(res.telegram_scan ? { tgResult: res.telegram_scan } : {}),
      });
      onSaved();
      pushToast(`Profilage ${res.platform} terminé.`, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const threadMut = useMutation({
    mutationFn: () => api.analyzeSocmintThread(threadText, threadPlatform, true, 3),
    onSuccess: (res) => {
      patchSocmint({ threadResult: res });
      onSaved();
      pushToast(res.summary, res.copypaste_clusters.length > 0 ? "warning" : "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const dorksMut = useMutation({
    mutationFn: () => api.buildSocmintDorks({ query: dorkQuery.trim(), city: dorkCity.trim(), date_from: dorkFrom }),
    onSuccess: (res) => patchSocmint({ dorksRes: res }),
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  return (
    <div className="space-y-4">
      {/* 1. Scanner Telegram Paginé & Profileur URL Sociale */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (tgHandle.trim()) tgMut.mutate();
          }}
          className="rounded-xl border border-sky-500/35 bg-slate-900/80 p-4 space-y-2.5"
        >
          <div className="flex items-center justify-between gap-2">
            <div className="text-xs font-extrabold uppercase tracking-wider text-sky-300 flex items-center gap-1.5">
              <Send className="h-3.5 w-3.5" /> Scanner Telegram Public (Paginé)
            </div>
            <select
              aria-label="Nombre de pages Telegram"
              value={tgMaxPages}
              onChange={(e) => patchSocmint({ tgMaxPages: Number(e.target.value) })}
              className="rounded border border-slate-700 bg-slate-950 px-2 py-0.5 text-[10.5px] text-slate-200"
            >
              <option value={1}>1 page (~20 msgs)</option>
              <option value={3}>3 pages (~60 msgs)</option>
              <option value={5}>5 pages (~100 msgs)</option>
              <option value={8}>8 pages (~160 msgs)</option>
            </select>
          </div>
          <div className="flex gap-2">
            <input
              type="text"
              value={tgHandle}
              onChange={(e) => patchSocmint({ tgHandle: e.target.value })}
              placeholder="@canal_public ou https://t.me/..."
              className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
              required
            />
            <button
              type="submit"
              disabled={tgMut.isPending}
              className="inline-flex items-center gap-1 rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-sky-500 disabled:opacity-50"
            >
              {tgMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Search className="h-3.5 w-3.5" />}
              Scanner
            </button>
          </div>
        </form>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (socialUrl.trim()) urlMut.mutate();
          }}
          className="rounded-xl border border-emerald-500/35 bg-slate-900/80 p-4 space-y-2.5"
        >
          <div className="text-xs font-extrabold uppercase tracking-wider text-emerald-300 flex items-center gap-1.5">
            <Radio className="h-3.5 w-3.5" /> Profileur Rapide Lien Social (TikTok, YT, FB, X, Bluesky, GitHub)
          </div>
          <div className="flex gap-2">
            <input
              type="url"
              value={socialUrl}
              onChange={(e) => patchSocmint({ socialUrl: e.target.value })}
              placeholder="https://www.tiktok.com/... ou https://bsky.app/profile/..."
              className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
              required
            />
            <button
              type="submit"
              disabled={urlMut.isPending}
              className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              {urlMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
              Profiler
            </button>
          </div>
        </form>
      </div>

      {/* Résultat Scanner Telegram */}
      {tgResult && (
        <div className="rounded-xl border border-sky-500/40 bg-slate-900/85 p-4 space-y-3 text-xs">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="flex items-center gap-3">
              {tgResult.avatar_url && (
                <img
                  src={`/api/media/proxy?url=${encodeURIComponent(tgResult.avatar_url)}`}
                  alt={tgResult.title}
                  onError={(e) => { (e.currentTarget as HTMLImageElement).style.display = "none"; }}
                  className="h-12 w-12 rounded-full object-cover border border-sky-400"
                />
              )}
              <div>
                <div className="text-sm font-extrabold text-white">
                  {tgResult.title} <span className="text-sky-300 font-mono">@{tgResult.handle}</span>
                </div>
                <div className="text-[11px] text-slate-400">
                  {tgResult.subscribers || "Abonnés N/A"} · {tgResult.posts_analyzed} posts ({tgResult.pages_fetched ?? 1} p.) · Transferts : <strong>{tgResult.forward_ratio_pct}%</strong>
                  {tgResult.amplification_centrality && tgResult.amplification_centrality.unique_forwarded_sources > 0 && (
                    <> · {tgResult.amplification_centrality.unique_forwarded_sources} source(s) relayée(s)</>
                  )}
                </div>
              </div>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {tgResult.investigation && (
                <a
                  href={`/api/socmint/${tgResult.investigation.id}/report`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-slate-800"
                >
                  <Printer className="h-3 w-3" /> A4
                </a>
              )}
              {tgResult.avatar_url && (
                <button
                  type="button"
                  onClick={() => onPivotAvatarUrl(tgResult.avatar_url, `tg:@${tgResult.handle}`)}
                  className="rounded-lg bg-amber-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-amber-500"
                >
                  Autopsie Avatar
                </button>
              )}
              {tgResult.stylometry_corpus_sample.length >= 30 && (
                <button
                  type="button"
                  onClick={() => onSendTextToStylometry(tgResult.stylometry_corpus_sample, `tg:@${tgResult.handle}`)}
                  className="rounded-lg bg-violet-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-violet-500"
                >
                  Envoyer en Stylométrie
                </button>
              )}
            </div>
          </div>

          {tgResult.bio && <p className="text-[11px] text-slate-300 bg-slate-950/75 rounded-lg p-2.5">{tgResult.bio}</p>}

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-[11px]">
            <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-2.5 space-y-1">
              <div className="font-bold text-rose-300">Canaux relayés (Forwarded From)</div>
              {tgResult.top_forwarded_sources.length === 0 ? (
                <div className="text-slate-500">Contenu majoritairement original.</div>
              ) : (
                tgResult.top_forwarded_sources.map((f, i) => (
                  <div key={i} className="flex justify-between gap-2">
                    {f.source.startsWith("@") ? (
                      <button
                        type="button"
                        onClick={() => onPivotUsername(f.source)}
                        className="text-slate-200 hover:text-cyan-300 truncate text-left"
                      >
                        {f.source}
                      </button>
                    ) : (
                      <span className="text-slate-200 truncate">{f.source}</span>
                    )}
                    <strong className="text-rose-300 shrink-0">{f.count}×</strong>
                  </div>
                ))
              )}
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-2.5 space-y-1">
              <div className="font-bold text-cyan-300">Mentions @ &amp; Pivots</div>
              <div className="flex flex-wrap gap-1">
                {tgResult.top_mentions.map((m, i) => (
                  <button
                    key={i}
                    type="button"
                    onClick={() => onPivotUsername(m.handle)}
                    className="rounded bg-cyan-950/50 border border-cyan-500/40 px-1.5 py-0.5 text-[10px] text-cyan-200 hover:bg-cyan-900"
                  >
                    {m.handle} ({m.count})
                  </button>
                ))}
                {tgResult.top_mentions.length === 0 && <span className="text-slate-500">Aucune mention.</span>}
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-2.5 space-y-1.5">
              <div className="font-bold text-amber-300">Hashtags, Téléphones &amp; Domaines Externes</div>
              <div className="flex flex-wrap gap-1">
                {tgResult.top_hashtags.slice(0, 8).map((h, i) => (
                  <span key={i} className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-amber-200">{h.tag}</span>
                ))}
                {tgResult.phones_found.map((p, i) => (
                  <span key={`p-${i}`} className="rounded bg-emerald-950/50 border border-emerald-500/40 px-1.5 py-0.5 font-mono text-[10px] text-emerald-200">{p}</span>
                ))}
              </div>
              {tgResult.top_external_domains.length > 0 && (
                <div className="pt-1 border-t border-slate-800 space-y-0.5">
                  <div className="text-[10px] font-bold text-sky-300">Domaines liés :</div>
                  {tgResult.top_external_domains.slice(0, 6).map((d, i) => (
                    <div key={i} className="flex justify-between font-mono text-[10px] text-slate-300">
                      <span className="truncate">{d.domain}</span>
                      <span className="text-sky-300">{d.count}×</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          {tgResult.recent_posts.length > 0 && (
            <details className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5">
              <summary className="cursor-pointer font-bold text-slate-200 text-[11px]">
                Dernières publications extraites ({tgResult.recent_posts.length})
              </summary>
              <div className="mt-2 space-y-1.5 max-h-48 overflow-y-auto pr-1">
                {tgResult.recent_posts.slice(0, 10).map((rp, i) => (
                  <div key={i} className="rounded border border-slate-800/80 bg-slate-900/70 p-2 text-[10.5px]">
                    <div className="flex flex-wrap justify-between gap-2 text-[9.5px] text-slate-400 font-mono">
                      <span>{rp.datetime}</span>
                      {rp.forwarded_from && <span className="text-rose-300">Fwd: {rp.forwarded_from}</span>}
                      {rp.views && <span>{rp.views} vues</span>}
                    </div>
                    <p className="text-slate-200 mt-0.5">{rp.text}</p>
                  </div>
                ))}
              </div>
            </details>
          )}

          {tgResult.chronobiology && (
            <div className="pt-2 border-t border-slate-800 space-y-2">
              <div className="font-bold text-cyan-300">Chronobiologie Automatique du Canal</div>
              <ChronoHeatmapGrid profile={tgResult.chronobiology.profile_a} />
            </div>
          )}
        </div>
      )}

      {/* Résultat Profileur URL Sociale */}
      {urlResult && (
        <div className="rounded-xl border border-emerald-500/35 bg-slate-900/85 p-4 space-y-2 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <span className="rounded bg-emerald-600/30 px-2 py-0.5 text-[10px] font-bold uppercase text-emerald-200 mr-2">{urlResult.platform}</span>
              <strong className="text-white">{urlResult.title || urlResult.url}</strong>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {urlResult.investigation && (
                <a
                  href={`/api/socmint/${urlResult.investigation.id}/report`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] font-bold text-white hover:bg-slate-800"
                >
                  <Printer className="h-3 w-3" /> A4
                </a>
              )}
              {urlResult.handle && (
                <button
                  type="button"
                  onClick={() => onPivotUsername(urlResult.handle)}
                  className="rounded-lg bg-cyan-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-cyan-500"
                >
                  Chasser {urlResult.handle}
                </button>
              )}
            </div>
          </div>
          <div className="text-[11px] text-slate-300 flex flex-wrap gap-3">
            {urlResult.author && <span>Auteur : <strong>{urlResult.author}</strong></span>}
            {urlResult.upload_date && <span>Date : <strong>{urlResult.upload_date}</strong></span>}
            {urlResult.view_count != null && <span>Vues : <strong>{urlResult.view_count.toLocaleString()}</strong></span>}
            {urlResult.comment_count != null && <span>Commentaires : <strong>{urlResult.comment_count.toLocaleString()}</strong></span>}
          </div>
          {urlResult.description && <p className="text-[11px] text-slate-400 whitespace-pre-wrap max-h-28 overflow-y-auto">{urlResult.description}</p>}
          {((urlResult.mentions?.length || 0) > 0 || (urlResult.phones?.length || 0) > 0 || (urlResult.emails?.length || 0) > 0) && (
            <div className="flex flex-wrap gap-1.5 pt-1">
              {(urlResult.mentions || []).map((m, i) => (
                <button
                  key={`um-${i}`}
                  type="button"
                  onClick={() => onPivotUsername(m)}
                  className="rounded border border-cyan-500/40 bg-cyan-950/40 px-1.5 py-0.5 text-[10px] text-cyan-200 hover:bg-cyan-900"
                >
                  {m}
                </button>
              ))}
              {(urlResult.emails || []).map((em, i) => (
                <span key={`ue-${i}`} className="rounded bg-emerald-950/50 border border-emerald-500/35 px-1.5 py-0.5 font-mono text-[10px] text-emerald-200">{em}</span>
              ))}
              {(urlResult.phones || []).map((ph, i) => (
                <span key={`up-${i}`} className="rounded bg-amber-950/50 border border-amber-500/35 px-1.5 py-0.5 font-mono text-[10px] text-amber-200">{ph}</span>
              ))}
            </div>
          )}
        </div>
      )}

      {/* 2. Analyseur de Fil / Commentaires Facebook, TikTok, X, WhatsApp, JSON */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-xs font-extrabold uppercase tracking-wider text-amber-300 flex items-center gap-1.5">
            <MessageSquare className="h-4 w-4" />
            Analyseur de Fil Multi-Formats (WhatsApp/+253, JSON, FB/X/TikTok · FR/AR/SO/AM · SimHash O(N))
          </h3>
          <select
            aria-label="Plateforme du fil"
            value={threadPlatform}
            onChange={(e) => patchSocmint({ threadPlatform: e.target.value })}
            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-white"
          >
            <option value="facebook">Facebook</option>
            <option value="tiktok">TikTok</option>
            <option value="x">X / Twitter</option>
            <option value="whatsapp">WhatsApp (.txt Android / iOS)</option>
            <option value="telegram">Telegram / JSON</option>
          </select>
        </div>
        <textarea
          rows={4}
          value={threadText}
          onChange={(e) => patchSocmint({ threadText: e.target.value })}
          placeholder="Collez un export WhatsApp Android/iOS, un JSON de commentaires ou un fil Facebook/TikTok/X (FR, Arabe, Somali, Amharique)..."
          className="w-full rounded-lg border border-slate-700 bg-slate-950 p-2.5 text-xs text-white placeholder:text-slate-500"
        />
        <button
          type="button"
          disabled={threadMut.isPending || threadText.trim().length < 20}
          onClick={() => threadMut.mutate()}
          className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-amber-500 disabled:opacity-45"
        >
          {threadMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Users className="h-3.5 w-3.5" />}
          Analyser ce fil SOCMINT
        </button>

        {threadResult && (
          <div className="space-y-3 pt-2 border-t border-slate-800 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="font-bold text-slate-200">
                {threadResult.summary}
                {threadResult.detected_format && (
                  <span className="ml-2 rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-cyan-300">
                    format: {threadResult.detected_format}
                  </span>
                )}
              </div>
              {threadResult.investigation && (
                <a
                  href={`/api/socmint/${threadResult.investigation.id}/report`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-slate-800"
                >
                  <Printer className="h-3 w-3" /> Rapport A4
                </a>
              )}
            </div>

            {threadResult.copypaste_clusters.length > 0 && (
              <div className="rounded-lg border border-rose-500/45 bg-rose-950/35 p-2.5 space-y-1 text-rose-100">
                <div className="font-extrabold flex items-center gap-1">
                  <AlertTriangle className="h-3.5 w-3.5" /> CLUSTERS COPIÉS-COLLÉS / ASTROTURFING
                </div>
                {threadResult.copypaste_clusters.map((cl, i) => (
                  <div key={i} className="text-[11px]">
                    <strong>{cl.count}×</strong>
                    {cl.distinct_authors != null && ` (${cl.distinct_authors} auteur(s) — ${cl.cluster_kind === "self_spam_flood" ? "auto-spam" : "astroturfing multi-comptes"})`} : « {cl.sample_text} »
                  </div>
                ))}
              </div>
            )}

            {/* Top auteurs & Tonalité d'influence (FR/AR/SO/AM) */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 text-[11px]">
              {threadResult.top_authors.length > 0 && (
                <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-2.5 space-y-1">
                  <div className="font-bold text-slate-200">Participants actifs ({threadResult.top_authors.length})</div>
                  <div className="flex flex-wrap gap-1">
                    {threadResult.top_authors.slice(0, 12).map((a, i) => (
                      <span key={i} className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-200">
                        {a.name} <strong>({a.count})</strong>
                      </span>
                    ))}
                  </div>
                </div>
              )}
              {Object.keys(threadResult.influence_tone_hits || {}).length > 0 && (
                <div className="rounded-lg border border-amber-500/35 bg-amber-950/20 p-2.5 space-y-1">
                  <div className="font-bold text-amber-300">Marqueurs d&apos;Influence / Tonalité</div>
                  {Object.entries(threadResult.influence_tone_hits).map(([cat, kws]) => (
                    <div key={cat} className="text-[10.5px] text-amber-100">
                      <span className="font-bold uppercase text-[9.5px] text-amber-300">{cat} :</span> {kws.join(", ")}
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="flex flex-wrap gap-1.5">
              {threadResult.top_mentions.map((m, i) => (
                <button
                  key={`tm-${i}`}
                  type="button"
                  onClick={() => onPivotUsername(m.handle)}
                  className="rounded border border-cyan-500/40 bg-cyan-950/40 px-2 py-0.5 text-[10.5px] text-cyan-200 hover:bg-cyan-900"
                >
                  Chasser {m.handle} ({m.count})
                </button>
              ))}
              {threadResult.phones.map((p, i) => (
                <span key={`tp-${i}`} className="rounded border border-emerald-500/40 bg-emerald-950/40 px-2 py-0.5 font-mono text-[10.5px] text-emerald-200">
                  Tél: {p}
                </span>
              ))}
              {threadResult.top_hashtags.map((h, i) => (
                <span key={`th-${i}`} className="rounded bg-slate-800 px-2 py-0.5 text-[10.5px] text-amber-200">
                  {h.tag} ({h.count})
                </span>
              ))}
            </div>

            {threadResult.chronobiology && (
              <div className="pt-2 border-t border-slate-800 space-y-1.5">
                <div className="font-bold text-cyan-300">Chronobiologie Extraite du Fil (EAT +3)</div>
                <ChronoHeatmapGrid profile={threadResult.chronobiology.profile_a} />
              </div>
            )}
          </div>
        )}
      </div>

      {/* 3. Détecteur Automatique de Campagnes Coordonnées (CIB / DISARM) + Opérateurs SOCMINT */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="rounded-xl border border-rose-500/30 bg-slate-900/80 p-4 space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-xs font-extrabold uppercase tracking-wider text-rose-300 flex items-center gap-1.5">
              <Activity className="h-4 w-4" /> Campagnes Coordonnées (CIB / DISARM · 72h)
            </h3>
            <button
              type="button"
              onClick={() => qc.invalidateQueries({ queryKey: ["socmint-cib-campaigns"] })}
              className="text-[11px] text-cyan-300 hover:underline"
            >
              Actualiser
            </button>
          </div>
          {cibQuery.data?.press_syndications_filtered ? (
            <div className="text-[10px] text-slate-400">
              {cibQuery.data.press_syndications_filtered} reprise(s) médiatique(s) synchrone(s) presse grade A/B filtrée(s) automatiquement.
            </div>
          ) : null}

          {cibQuery.isLoading ? (
            <div className="flex items-center gap-2 text-[11px] text-slate-400 py-2">
              <Loader2 className="h-3.5 w-3.5 animate-spin" /> Analyse des rafales CIB...
            </div>
          ) : cibQuery.isError ? (
            <div className="rounded-lg border border-rose-500/40 bg-rose-950/30 p-2 text-[11px] text-rose-200">
              Erreur CIB : {(cibQuery.error as Error)?.message || "impossible de charger"}
            </div>
          ) : (cibQuery.data?.campaigns || []).length === 0 ? (
            <p className="text-[11px] text-slate-400">
              Aucune rafale coordonnée suspecte (&ge; 3 sources/canaux hors syndication presse A/B en &le; 35 min) détectée sur les dernières 72 h.
            </p>
          ) : (
            <div className="space-y-2 max-h-72 overflow-y-auto pr-1">
              {(cibQuery.data?.campaigns || []).map((c, idx) => (
                <div key={idx} className="rounded-lg border border-slate-800 bg-slate-950/80 p-2.5 text-[11px] space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-bold text-white truncate">{c.headline}</span>
                    <span className="rounded bg-rose-600/30 border border-rose-500/50 px-1.5 py-0.5 font-mono text-[10px] font-bold text-rose-200 shrink-0">
                      CIB {c.coordination_score}/100
                    </span>
                  </div>
                  <div className="text-slate-400">
                    Patient Zéro : <strong className="text-cyan-300">{c.patient_zero_source}</strong> · {c.distinct_sources_count} sources en <strong>{c.burst_span_minutes} min</strong>
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {c.disarm_tags.map((dt, i) => (
                      <span key={i} className="rounded bg-slate-800 px-1.5 py-0.5 text-[9.5px] text-amber-200">{dt}</span>
                    ))}
                  </div>
                  {c.amplifiers && c.amplifiers.length > 0 && (
                    <div className="flex flex-wrap gap-1 pt-1 border-t border-slate-800/80">
                      {c.amplifiers.slice(0, 6).map((amp, ai) => (
                        <span key={ai} className="rounded bg-slate-900 border border-slate-800 px-1.5 py-0.5 font-mono text-[9.5px] text-slate-300">
                          {amp.source} <span className="text-cyan-400">+{amp.delay_min}m</span>
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Opérateurs SOCMINT Pro */}
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-2.5">
          <h3 className="text-xs font-extrabold uppercase tracking-wider text-cyan-300">
            Opérateurs SOCMINT Pro (Facebook / TikTok / X / Telegram / .dj)
          </h3>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (dorkQuery.trim()) dorksMut.mutate();
            }}
            className="grid grid-cols-1 sm:grid-cols-3 gap-2"
          >
            <input
              type="text"
              value={dorkQuery}
              onChange={(e) => patchSocmint({ dorkQuery: e.target.value })}
              placeholder="Pseudo, nom, n° +253..."
              className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
              required
            />
            <input
              type="text"
              value={dorkCity}
              onChange={(e) => patchSocmint({ dorkCity: e.target.value })}
              placeholder="Zone (Djibouti)"
              className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
            />
            <div className="flex gap-1.5">
              <input
                type="date"
                value={dorkFrom}
                onChange={(e) => patchSocmint({ dorkFrom: e.target.value })}
                className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-[11px] text-white"
              />
              <button
                type="submit"
                className="rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-cyan-500"
              >
                Générer
              </button>
            </div>
          </form>
          {dorksRes && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 pt-1">
              {dorksRes.dorks.map((dk, i) => {
                const href = getCleanArticleUrl(dk.url);
                return href !== "#" ? (
                  <a
                    key={i}
                    href={href}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="flex items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/80 px-2.5 py-1.5 text-[11px] text-slate-200 hover:border-cyan-500/50"
                  >
                    <span className="truncate font-semibold">{dk.platform}</span>
                    <ExternalLink className="h-3 w-3 text-cyan-400 shrink-0" />
                  </a>
                ) : null;
              })}
            </div>
          )}
        </div>
      </div>

      {/* Checklist d'attribution rapide */}
      <div className="rounded-lg border border-emerald-500/25 bg-emerald-950/15 px-3 py-2 text-[11px] text-emerald-200 flex items-center gap-2">
        <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
        <span>
          Astuce enquêteur : vos saisies et résultats restent sauvegardés en mémoire lors de chaque pivot (<code>@pseudo</code>, <strong>Autopsie Avatar</strong>, <strong>Stylométrie</strong>) et chaque enquête est scellée par bundle JSON SHA-256 vérifiable !
        </span>
      </div>
    </div>
  );
}
