import { useState } from "react";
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
import type {
  ChronobiologyResponse,
  ChronobiologySingleProfile,
  SocmintDorksResponse,
  SocialProfileUrlResponse,
  StylometryResponse,
  TelegramScanResponse,
  ThreadAnalyzeResponse,
} from "../../types/api";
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
        <span>Sommeil détecté : <strong className="text-cyan-300">{profile.sleep_window_eat}</strong> ({profile.sleep_window_utc})</span>
        <span>Fuseau probable : <strong className={profile.tz_mismatch_alert ? "text-rose-300" : "text-emerald-300"}>{profile.inferred_tz_label}</strong></span>
        <span>Score Bot : <strong className={profile.bot_score >= 55 ? "text-rose-300" : "text-slate-200"}>{profile.bot_score}/100</strong></span>
      </div>
    </div>
  );
}

export function StylometrySubpanel({
  initialUnknownText,
  onSaved,
}: {
  initialUnknownText?: string;
  onSaved: () => void;
}) {
  const pushToast = useDeskStore((s) => s.pushToast);
  const [unknownLabel, setUnknownLabel] = useState("Compte Avatar Anonyme");
  const [unknownText, setUnknownText] = useState(initialUnknownText || "");
  const [candidates, setCandidates] = useState<Array<{ name: string; text: string }>>([
    { name: "Suspect #1 (Compte connu)", text: "" },
    { name: "Suspect #2 (Autre compte)", text: "" },
  ]);
  const [result, setResult] = useState<StylometryResponse | null>(null);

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
      setResult(res);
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
            Stylométrie Forensique Multilingue (Burrows&apos; Delta + N-grammes FR/AR/EN/SO — 100 % CPU Offline)
          </h3>
          <p className="text-[11px] text-slate-400">
            Compare l&apos;empreinte digitale d&apos;écriture (fautes récurrentes, ponctuation, abréviations, emojis favoris, rythme) d&apos;un <strong>compte avatar anonyme</strong> contre 1 à 5 comptes suspects — même sans photo ni pseudo commun.
          </p>
        </div>

        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              value={unknownLabel}
              onChange={(e) => setUnknownLabel(e.target.value)}
              placeholder="Nom du compte avatar anonyme..."
              className="rounded-lg border border-violet-500/40 bg-slate-950 px-3 py-1.5 text-xs font-bold text-white"
            />
            <span className="text-[11px] text-slate-400">Collez 3 à 15 posts/commentaires du compte anonyme :</span>
          </div>
          <textarea
            rows={4}
            value={unknownText}
            onChange={(e) => setUnknownText(e.target.value)}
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
                onClick={() => setCandidates((prev) => [...prev, { name: `Suspect #${prev.length + 1}`, text: "" }])}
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
                      setCandidates((prev) => prev.map((c, i) => (i === idx ? { ...c, name: e.target.value } : c)))
                    }
                    className="flex-1 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs font-bold text-white"
                  />
                  {candidates.length > 1 && (
                    <button
                      type="button"
                      onClick={() => setCandidates((prev) => prev.filter((_, i) => i !== idx))}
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
                    setCandidates((prev) => prev.map((c, i) => (i === idx ? { ...c, text: e.target.value } : c)))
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
              Résultats d&apos;attribution pour <span className="text-violet-300">{result.unknown_label}</span> ({result.unknown_stats.word_count} mots)
            </div>
            <span className="text-[11px] text-slate-400">{result.confidence_note}</span>
          </div>

          <div className="space-y-2.5">
            {result.rankings.map((r, idx) => (
              <div key={idx} className="rounded-xl border border-slate-800 bg-slate-950/85 p-3 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-xs font-extrabold text-white">
                    #{idx + 1} · {r.candidate_name}
                  </div>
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
                <div className="h-2 rounded-full bg-slate-800 overflow-hidden">
                  <div
                    style={{ width: `${r.score_pct}%` }}
                    className={r.score_pct >= 72 ? "h-full bg-rose-500" : r.score_pct >= 52 ? "h-full bg-amber-500" : "h-full bg-cyan-500"}
                  />
                </div>
                <div className="text-[11px] text-slate-300">{r.verdict}</div>
                <div className="flex flex-wrap gap-2 text-[10.5px] font-mono text-slate-400">
                  <span>N-grammes car.: {r.char_ngram_pct}%</span>
                  <span>Burrows&apos; Delta: {r.burrows_delta_pct}%</span>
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
        </div>
      )}
    </div>
  );
}

export function ChronobiologySubpanel({ onSaved }: { onSaved: () => void }) {
  const pushToast = useDeskStore((s) => s.pushToast);
  const [labelA, setLabelA] = useState("Compte Avatar");
  const [tsA, setTsA] = useState("");
  const [claimedTz, setClaimedTz] = useState(3);
  const [inputTz, setInputTz] = useState(3);
  const [labelB, setLabelB] = useState("Compte Suspect B");
  const [tsB, setTsB] = useState("");
  const [result, setResult] = useState<ChronobiologyResponse | null>(null);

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
      setResult(res);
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
            Chronobiologie &amp; Inférence du Vrai Fuseau Horaire (Heatmap 24h × 7j + Détecteur Bots)
          </h3>
          <p className="text-[11px] text-slate-400">
            Collez des dates/heures de posts (`2026-12-18 14:22` ou `18/12/2026 14:22`, exports Facebook/Telegram/X) : OpenVeille isole la <strong>fenêtre de sommeil</strong>, déduit le <strong>fuseau horaire réel de l&apos;opérateur</strong> et détecte les bots ou relais entre 2 comptes.
          </p>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 text-xs">
          <input
            type="text"
            value={labelA}
            onChange={(e) => setLabelA(e.target.value)}
            placeholder="Nom du compte analysé"
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
          />
          <select
            aria-label="Fuseau revendiqué"
            value={claimedTz}
            onChange={(e) => setClaimedTz(Number(e.target.value))}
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
            onChange={(e) => setInputTz(Number(e.target.value))}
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
            onChange={(e) => setTsA(e.target.value)}
            placeholder={"Horodatages du Compte Avatar (min 5 dates/heures) :\n2026-12-10 02:15\n2026-12-10 03:40\n2026-12-11 01:55\n..."}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 p-2.5 font-mono text-[11px] text-white placeholder:text-slate-500"
          />
          <div className="space-y-1.5">
            <input
              type="text"
              value={labelB}
              onChange={(e) => setLabelB(e.target.value)}
              placeholder="Optionnel : nom du 2e compte (corrélation relais)"
              className="w-full rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1 text-xs text-slate-300"
            />
            <textarea
              rows={4}
              value={tsB}
              onChange={(e) => setTsB(e.target.value)}
              placeholder="Optionnel : horodatages du 2e compte pour tester s'ils sont tenus par le même opérateur (relais <15 min, 0 collision)..."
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
          <div
            className={`rounded-lg border p-3 text-xs font-bold ${
              result.profile_a.tz_mismatch_alert || result.profile_a.bot_score >= 55
                ? "border-rose-500/50 bg-rose-950/40 text-rose-100"
                : "border-emerald-500/40 bg-emerald-950/30 text-emerald-100"
            }`}
          >
            {result.profile_a.verdict}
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
            <div className="rounded-lg border border-cyan-500/40 bg-cyan-950/25 p-3 text-xs text-cyan-100 space-y-1">
              <div className="font-extrabold">Corrélation avec {result.comparison_b.label_b}</div>
              <div>{result.comparison_b.verdict}</div>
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
  onSendTextToStylometry: (text: string) => void;
}) {
  const pushToast = useDeskStore((s) => s.pushToast);
  const qc = useQueryClient();

  const [tgHandle, setTgHandle] = useState("");
  const [tgResult, setTgResult] = useState<TelegramScanResponse | null>(null);

  const [socialUrl, setSocialUrl] = useState("");
  const [urlResult, setUrlResult] = useState<SocialProfileUrlResponse | null>(null);

  const [threadPlatform, setThreadPlatform] = useState("facebook");
  const [threadText, setThreadText] = useState("");
  const [threadResult, setThreadResult] = useState<ThreadAnalyzeResponse | null>(null);

  const [dorkQuery, setDorkQuery] = useState("");
  const [dorkCity, setDorkCity] = useState("Djibouti");
  const [dorkFrom, setDorkFrom] = useState("");
  const [dorksRes, setDorksRes] = useState<SocmintDorksResponse | null>(null);

  const cibQuery = useQuery({
    queryKey: ["socmint-cib-campaigns"],
    queryFn: () => api.getSocmintCibCampaigns(72, 35),
    staleTime: 60_000,
  });

  const tgMut = useMutation({
    mutationFn: () => api.scanSocmintTelegram(tgHandle.trim(), 3),
    onSuccess: (res) => {
      setTgResult(res);
      onSaved();
      pushToast(`Canal Telegram @${res.handle} analysé (${res.posts_analyzed} posts).`, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const urlMut = useMutation({
    mutationFn: () => api.profileSocmintUrl(socialUrl.trim()),
    onSuccess: (res) => {
      setUrlResult(res);
      onSaved();
      pushToast(`Profilage ${res.platform} terminé.`, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const threadMut = useMutation({
    mutationFn: () => api.analyzeSocmintThread(threadText, threadPlatform, true),
    onSuccess: (res) => {
      setThreadResult(res);
      onSaved();
      pushToast(res.summary, res.copypaste_clusters.length > 0 ? "warning" : "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const dorksMut = useMutation({
    mutationFn: () => api.buildSocmintDorks({ query: dorkQuery.trim(), city: dorkCity.trim(), date_from: dorkFrom }),
    onSuccess: (res) => setDorksRes(res),
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  return (
    <div className="space-y-4">
      {/* 1. Scanner Telegram Profond & Profileur URL Sociale */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (tgHandle.trim()) tgMut.mutate();
          }}
          className="rounded-xl border border-sky-500/35 bg-slate-900/80 p-4 space-y-2.5"
        >
          <div className="text-xs font-extrabold uppercase tracking-wider text-sky-300 flex items-center gap-1.5">
            <Send className="h-3.5 w-3.5" /> Scanner SOCMINT Telegram Public (Graphe Transferts &amp; Sommeil)
          </div>
          <div className="flex gap-2">
            <input
              type="text"
              value={tgHandle}
              onChange={(e) => setTgHandle(e.target.value)}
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
            <Radio className="h-3.5 w-3.5" /> Profileur Rapide Lien Social (TikTok, YouTube, Facebook, X, Bluesky)
          </div>
          <div className="flex gap-2">
            <input
              type="url"
              value={socialUrl}
              onChange={(e) => setSocialUrl(e.target.value)}
              placeholder="https://www.tiktok.com/... ou https://www.facebook.com/..."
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
                  className="h-12 w-12 rounded-full object-cover border border-sky-400"
                />
              )}
              <div>
                <div className="text-sm font-extrabold text-white">{tgResult.title} <span className="text-sky-300 font-mono">@{tgResult.handle}</span></div>
                <div className="text-[11px] text-slate-400">
                  {tgResult.subscribers || "Abonnés N/A"} · {tgResult.posts_analyzed} posts analysés · Taux de transfert : <strong>{tgResult.forward_ratio_pct}%</strong>
                </div>
              </div>
            </div>
            <div className="flex flex-wrap gap-1.5">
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
                  onClick={() => onSendTextToStylometry(tgResult.stylometry_corpus_sample)}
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
                  <div key={i} className="flex justify-between">
                    <span className="text-slate-200 truncate">{f.source}</span>
                    <strong className="text-rose-300">{f.count}×</strong>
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
            <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-2.5 space-y-1">
              <div className="font-bold text-amber-300">Hashtags, Téléphones &amp; Domaines</div>
              <div className="flex flex-wrap gap-1">
                {tgResult.top_hashtags.slice(0, 8).map((h, i) => (
                  <span key={i} className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-amber-200">{h.tag}</span>
                ))}
                {tgResult.phones_found.map((p, i) => (
                  <span key={`p-${i}`} className="rounded bg-emerald-950/50 border border-emerald-500/40 px-1.5 py-0.5 font-mono text-[10px] text-emerald-200">{p}</span>
                ))}
              </div>
            </div>
          </div>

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
            {urlResult.handle && (
              <button
                type="button"
                onClick={() => onPivotUsername(urlResult.handle)}
                className="rounded-lg bg-cyan-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-cyan-500"
              >
                Chasser le pseudo {urlResult.handle}
              </button>
            )}
          </div>
          <div className="text-[11px] text-slate-300 flex flex-wrap gap-3">
            {urlResult.author && <span>Auteur : <strong>{urlResult.author}</strong></span>}
            {urlResult.upload_date && <span>Date : <strong>{urlResult.upload_date}</strong></span>}
            {urlResult.view_count != null && <span>Vues : <strong>{urlResult.view_count.toLocaleString()}</strong></span>}
            {urlResult.comment_count != null && <span>Commentaires : <strong>{urlResult.comment_count.toLocaleString()}</strong></span>}
          </div>
          {urlResult.description && <p className="text-[11px] text-slate-400 whitespace-pre-wrap max-h-28 overflow-y-auto">{urlResult.description}</p>}
        </div>
      )}

      {/* 2. Analyseur de Fil / Commentaires Facebook, TikTok, X, WhatsApp */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-xs font-extrabold uppercase tracking-wider text-amber-300 flex items-center gap-1.5">
            <MessageSquare className="h-4 w-4" />
            Analyseur de Fil de Commentaires / Posts (Détecteur Bots Copiés-Collés, +253, Participants)
          </h3>
          <select
            aria-label="Plateforme du fil"
            value={threadPlatform}
            onChange={(e) => setThreadPlatform(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-white"
          >
            <option value="facebook">Facebook</option>
            <option value="tiktok">TikTok</option>
            <option value="x">X / Twitter</option>
            <option value="whatsapp">WhatsApp</option>
            <option value="telegram">Telegram</option>
          </select>
        </div>
        <textarea
          rows={4}
          value={threadText}
          onChange={(e) => setThreadText(e.target.value)}
          placeholder="Collez ici une série de commentaires Facebook / TikTok / X / WhatsApp pour extraire les comptes, numéros +253, hashtags, tonalité et repérer les messages copiés-collés en meute..."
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
          <div className="space-y-2.5 pt-2 border-t border-slate-800 text-xs">
            <div className="font-bold text-slate-200">{threadResult.summary}</div>
            {threadResult.copypaste_clusters.length > 0 && (
              <div className="rounded-lg border border-rose-500/45 bg-rose-950/35 p-2.5 space-y-1 text-rose-100">
                <div className="font-extrabold flex items-center gap-1">
                  <AlertTriangle className="h-3.5 w-3.5" /> ALERTE ASTROTURFING / COMMENTAIRES COPIÉS-COLLÉS
                </div>
                {threadResult.copypaste_clusters.map((cl, i) => (
                  <div key={i} className="text-[11px]">
                    <strong>{cl.count}× identiques :</strong> « {cl.sample_text} »
                  </div>
                ))}
              </div>
            )}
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
          {(cibQuery.data?.campaigns || []).length === 0 ? (
            <p className="text-[11px] text-slate-400">
              Aucune rafale coordonnée (&ge; 3 sources/canaux distincts en &le; 35 min) détectée sur les dernières 72 h.
            </p>
          ) : (
            <div className="space-y-2 max-h-64 overflow-y-auto pr-1">
              {(cibQuery.data?.campaigns || []).map((c, idx) => (
                <div key={idx} className="rounded-lg border border-slate-800 bg-slate-950/80 p-2.5 text-[11px] space-y-1">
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
              onChange={(e) => setDorkQuery(e.target.value)}
              placeholder="Pseudo, nom, n° +253..."
              className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
              required
            />
            <input
              type="text"
              value={dorkCity}
              onChange={(e) => setDorkCity(e.target.value)}
              placeholder="Zone (Djibouti)"
              className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
            />
            <div className="flex gap-1.5">
              <input
                type="date"
                value={dorkFrom}
                onChange={(e) => setDorkFrom(e.target.value)}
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
              {dorksRes.dorks.map((dk, i) => (
                <a
                  key={i}
                  href={getCleanArticleUrl(dk.url)}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/80 px-2.5 py-1.5 text-[11px] text-slate-200 hover:border-cyan-500/50"
                >
                  <span className="truncate font-semibold">{dk.platform}</span>
                  <ExternalLink className="h-3 w-3 text-cyan-400 shrink-0" />
                </a>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Checklist d'attribution rapide */}
      <div className="rounded-lg border border-emerald-500/25 bg-emerald-950/15 px-3 py-2 text-[11px] text-emerald-200 flex items-center gap-2">
        <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
        <span>
          Astuce enquêteur : cliquez sur n&apos;importe quel <strong>@pseudo</strong> extrait ci-dessus pour le lancer dans le <strong>Chasseur 62 Plateformes</strong>, ou sur <strong>Autopsie Avatar</strong> pour le test StyleGAN + recherche inversée !
        </span>
      </div>
    </div>
  );
}
