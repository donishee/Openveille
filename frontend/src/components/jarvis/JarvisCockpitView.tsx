import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Bot,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Cpu,
  EyeOff,
  FileText,
  Globe,
  Layers,
  Loader2,
  Lock,
  Radio,
  RefreshCw,
  Send,
  Settings2,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Terminal,
  Zap,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import { useSocmintStore } from "../../stores/useSocmintStore";
import type {
  JarvisAnalyzeResponse,
  JarvisBriefing,
  JarvisBriefingSlot,
  JarvisConcordance,
  JarvisConcordanceStatus,
  JarvisQueryResponse,
  JarvisSettings,
  JarvisSourceRef,
  JarvisWindowHours,
  JarvisZoneSummary,
} from "../../types/api";
import { formatRelativeTime } from "../../utils/safe";

const WINDOW_OPTIONS: JarvisWindowHours[] = [6, 12, 24, 48];

const CANONICAL_ZONES: Array<{
  zone_id: string;
  zone_label: string;
  hint: string;
}> = [
  {
    zone_id: "corridor_ethiopie",
    zone_label: "Corridor Éthiopie",
    hint: "Addis–Djibouti · Galafi · Guelileh · Afar",
  },
  {
    zone_id: "frontiere_somalie_somaliland",
    zone_label: "Frontière Somalie & Somaliland",
    hint: "Loyada · Zeila · Berbera · Al-Shabaab",
  },
  {
    zone_id: "frontiere_erythree",
    zone_label: "Frontière Érythrée",
    hint: "Ras Doumeira · Assab · Obock",
  },
  {
    zone_id: "maritime_mer_rouge_yemen",
    zone_label: "Mer Rouge & Bab el-Mandeb",
    hint: "Golfe d'Aden · Houthis · Câbles sous-marins",
  },
  {
    zone_id: "ports_bases_djibouti",
    zone_label: "Ports & Bases Djibouti",
    hint: "Doraleh · Damerjog · Camp Lemonnier · FAD",
  },
  {
    zone_id: "cyber_surface_dj",
    zone_label: "Surface Cyber .dj & IOC",
    hint: "Lookalike .dj · CVE KEV · Threat Feeds",
  },
  {
    zone_id: "terrorisme_trafics_desinfo",
    zone_label: "Terrorisme, Trafics & Désinfo",
    hint: "Attentats · Contrebande · Drift FB / Médias",
  },
];

const QUICK_PROMPTS: Array<{ label: string; question: string; zoneId?: string }> = [
  {
    label: "Galafi / Corridor Éthiopie",
    question: "Quelle est la situation sur le corridor Galafi / Guelileh et les axes Éthiopie sur les dernières 24h ?",
    zoneId: "corridor_ethiopie",
  },
  {
    label: "Bab el-Mandeb / Mer Rouge",
    question: "Quels incidents maritimes, menaces Houthis ou risques câbles sous-marins en Mer Rouge et Bab el-Mandeb ?",
    zoneId: "maritime_mer_rouge_yemen",
  },
  {
    label: "Surface Cyber .dj & IOC",
    question: "Quelles alertes critiques visent la surface .dj, les domaines institutionnels ou notre parc ?",
    zoneId: "cyber_surface_dj",
  },
  {
    label: "Loyada / Al-Shabaab",
    question: "Y a-t-il des signaux d'alerte près de Loyada, Zeila ou impliquant Al-Shabaab ?",
    zoneId: "frontiere_somalie_somaliland",
  },
];

const FLUX_LABELS: Record<string, { label: string; className: string }> = {
  article: {
    label: "Presse/RSS",
    className: "border-[#4c90f0]/40 bg-[#162436] text-[#8abbff]",
  },
  socmint_fb: {
    label: "SOCMINT FB",
    className: "border-amber-600/45 bg-amber-950/40 text-amber-300",
  },
  cyber: {
    label: "Cyber/IOC",
    className: "border-rose-600/45 bg-rose-950/40 text-rose-300",
  },
  page_diff: {
    label: "Diff Page",
    className: "border-emerald-700/45 bg-emerald-950/40 text-emerald-300",
  },
};

const FALLBACK_REASON_LABELS: Record<string, string> = {
  budget_exhausted: "Plafond mensuel atteint",
  daily_cap: "Plafond journalier atteint",
  ai_disabled: "Moteur IA désactivé",
  sovereign_strict: "Mode Souverain Strict",
  cooldown: "Cooldown auto actif",
  provider_error: "Fournisseur IA indisponible",
};

function getSeverityStyle(severity: string, score: number): {
  label: string;
  badge: string;
  scoreText: string;
  borderAccent: string;
} {
  if (severity === "critical" || score >= 75) {
    return {
      label: "CRITIQUE",
      badge: "border-rose-600/60 bg-rose-950/60 text-rose-300",
      scoreText: "text-rose-400",
      borderAccent: "border-l-2 border-l-[#cd4246]",
    };
  }
  if (severity === "high" || score >= 55) {
    return {
      label: "ÉLEVÉE",
      badge: "border-amber-600/60 bg-amber-950/50 text-amber-300",
      scoreText: "text-amber-400",
      borderAccent: "border-l-2 border-l-[#ec9a3c]",
    };
  }
  if (severity === "medium" || score >= 35) {
    return {
      label: "MOYENNE",
      badge: "border-[#4c90f0]/50 bg-[#162436] text-[#8abbff]",
      scoreText: "text-[#8abbff]",
      borderAccent: "border-l-2 border-l-[#4c90f0]",
    };
  }
  return {
    label: "FAIBLE",
    badge: "border-[#383e47] bg-[#252a31] text-slate-300",
    scoreText: "text-slate-300",
    borderAccent: "",
  };
}

function parseSourceRefToken(rawRef: string): { refId: string; sourceType: string; sourceId: number } | null {
  const clean = rawRef.trim().replace(/^\[|\]$/g, "");
  const hashMatch = clean.match(/^#(\d+)$/);
  if (hashMatch) {
    return { refId: `article:${hashMatch[1]}`, sourceType: "article", sourceId: Number(hashMatch[1]) };
  }
  const typedMatch = clean.match(/^(article|fb_post|fb_event|ioc|surface|advisory|threat_feed|diff):(\d+)$/);
  if (!typedMatch) return null;
  return {
    refId: `${typedMatch[1]}:${typedMatch[2]}`,
    sourceType: typedMatch[1],
    sourceId: Number(typedMatch[2]),
  };
}

function getSourceRefTypeLabel(sourceType: string): string {
  switch (sourceType) {
    case "article":
      return "Dépêche";
    case "fb_post":
      return "Post FB";
    case "fb_event":
      return "Drift FB";
    case "ioc":
      return "IOC";
    case "surface":
      return "Surface .dj";
    case "advisory":
      return "Avis CVE";
    case "threat_feed":
      return "Threat Feed";
    case "diff":
      return "Diff Page";
    default:
      return sourceType;
  }
}

function navigateToJarvisRef(
  sourceType: string,
  sourceId: number,
  pushToast: (text: string, tone?: "info" | "success" | "warning" | "error") => void
) {
  const desk = useDeskStore.getState();
  const socmint = useSocmintStore.getState();

  switch (sourceType) {
    case "article":
      desk.setActiveSection("desk");
      desk.selectArticle(sourceId);
      break;
    case "fb_post":
    case "fb_event":
      desk.setActiveSection("cyber");
      desk.setActiveCyberTab("socmint");
      socmint.setSubTab("facebook");
      break;
    case "ioc":
      desk.setActiveSection("cyber");
      desk.setActiveCyberTab("iocs");
      break;
    case "surface":
      desk.setActiveSection("cyber");
      desk.setActiveCyberTab("surface");
      break;
    case "advisory":
    case "threat_feed":
      desk.setActiveSection("cyber");
      desk.setActiveCyberTab("radar");
      break;
    case "diff":
      desk.setActiveSection("sources");
      desk.setActiveSourcesTab("monitors");
      break;
    default:
      pushToast(`Référence ${sourceType}:${sourceId} non mappée.`, "info");
  }
}

function JarvisCitedText({
  text,
  onNavigate,
}: {
  text: string;
  onNavigate: (sourceType: string, sourceId: number) => void;
}) {
  const pattern = /(\[(?:article|fb_post|fb_event|ioc|surface|advisory|threat_feed|diff):\d+\]|\[#\d+\])/g;
  const parts = (text ?? "").split(pattern);

  return (
    <>
      {parts.map((part, idx) => {
        const parsed = parseSourceRefToken(part);
        if (parsed && part.startsWith("[") && part.endsWith("]")) {
          return (
            <button
              key={`${parsed.refId}-${idx}`}
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onNavigate(parsed.sourceType, parsed.sourceId);
              }}
              title={`Ouvrir ${parsed.refId}`}
              aria-label={`Ouvrir la source ${parsed.refId}`}
              className="mx-0.5 inline-flex items-center rounded-[3px] border border-[#4c90f0]/45 bg-[#4c90f0]/15 px-1.5 py-0.5 ov-mono text-[10px] font-semibold text-[#8abbff] hover:border-[#4c90f0] hover:bg-[#4c90f0]/30 hover:text-white transition-colors align-baseline cursor-pointer"
            >
              {parsed.refId}
            </button>
          );
        }
        return <Fragment key={idx}>{part}</Fragment>;
      })}
    </>
  );
}

function ProvenanceBadge({
  llmUsed,
  cached,
  provider,
  model,
  fallbackReason,
}: {
  llmUsed: boolean;
  cached?: boolean;
  provider?: string;
  model?: string;
  fallbackReason?: string | null;
}) {
  const reasonLabel = fallbackReason ? FALLBACK_REASON_LABELS[fallbackReason] || fallbackReason : null;
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {llmUsed ? (
        <span className="inline-flex items-center gap-1 rounded-[3px] border border-[#4c90f0]/50 bg-[#162436] px-2 py-0.5 ov-mono text-[10px] font-semibold text-[#8abbff]">
          <Sparkles className="h-3 w-3 text-[#4c90f0]" aria-hidden="true" />
          LLM{provider ? ` · ${provider}` : ""}{model ? ` (${model})` : ""}
        </span>
      ) : (
        <span className="inline-flex items-center gap-1 rounded-[3px] border border-emerald-700/50 bg-emerald-950/50 px-2 py-0.5 ov-mono text-[10px] font-semibold text-emerald-300">
          <Cpu className="h-3 w-3 text-emerald-400" aria-hidden="true" />
          Déterministe (0 token)
        </span>
      )}
      {cached && (
        <span className="rounded-[3px] border border-[#383e47] bg-[#252a31] px-1.5 py-0.5 ov-mono text-[10px] text-slate-300">
          Cache
        </span>
      )}
      {!llmUsed && reasonLabel && (
        <span className="rounded-[3px] border border-amber-600/45 bg-amber-950/40 px-1.5 py-0.5 text-[10px] text-amber-300">
          Repli : {reasonLabel}
        </span>
      )}
    </div>
  );
}

function VerifiedSourcePills({
  verifiedSources,
  rawRefs,
  onNavigate,
}: {
  verifiedSources?: JarvisSourceRef[];
  rawRefs?: string[];
  onNavigate: (sourceType: string, sourceId: number) => void;
}) {
  const items = useMemo<JarvisSourceRef[]>(() => {
    if (verifiedSources && verifiedSources.length > 0) {
      return verifiedSources;
    }
    const seen = new Set<string>();
    const fallback: JarvisSourceRef[] = [];
    for (const r of rawRefs ?? []) {
      const parsed = parseSourceRefToken(r);
      if (!parsed || seen.has(parsed.refId)) continue;
      seen.add(parsed.refId);
      fallback.push({
        ref_id: parsed.refId,
        source_type: parsed.sourceType,
        source_id: parsed.sourceId,
        title: `${getSourceRefTypeLabel(parsed.sourceType)} #${parsed.sourceId}`,
        source_name: getSourceRefTypeLabel(parsed.sourceType),
        published_at: "",
      });
    }
    return fallback;
  }, [verifiedSources, rawRefs]);

  if (items.length === 0) return null;

  return (
    <div className="flex flex-wrap items-center gap-1.5 pt-1">
      {items.map((src) => (
        <button
          key={src.ref_id}
          type="button"
          onClick={() => onNavigate(src.source_type, src.source_id)}
          title={`${src.source_name} — ${src.title}`}
          className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#2f343c] bg-[#111418] px-2 py-1 text-[11px] text-slate-200 hover:border-[#4c90f0] hover:bg-[#162436] hover:text-white transition-colors cursor-pointer max-w-[290px]"
        >
          <span className="ov-mono text-[10px] font-semibold text-[#8abbff] shrink-0">
            {src.ref_id}
          </span>
          <span className="truncate text-slate-300">
            {src.source_name ? `${src.source_name} · ` : ""}
            {src.title}
          </span>
        </button>
      ))}
    </div>
  );
}

export function JarvisCockpitView() {
  const pushToast = useDeskStore((s) => s.pushToast);
  const queryClient = useQueryClient();

  const [hours, setHours] = useState<JarvisWindowHours>(24);
  const [selectedZone, setSelectedZone] = useState<string>("all");
  const [statusFilter, setStatusFilter] = useState<"active" | "all" | "acknowledged" | "dismissed">("active");
  const [minScoreFilter, setMinScoreFilter] = useState<number>(0);

  // Settings drawer
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settingsForm, setSettingsForm] = useState<JarvisSettings>({
    monthly_budget_usd: 3.0,
    daily_soft_cap_usd: 0.12,
    daily_max_calls: 20,
    min_auto_cooldown_minutes: 30,
    auto_analyze_critical: true,
    auto_trigger_threshold: 75,
    proactive_briefings_enabled: true,
    midday_hour_eat: 11,
    evening_hour_eat: 18,
  });

  // Copilot query state
  const [question, setQuestion] = useState("");
  const [queryResult, setQueryResult] = useState<JarvisQueryResponse | null>(null);
  const [queryError, setQueryError] = useState<string | null>(null);

  // Briefings state
  const [briefingSlot, setBriefingSlot] = useState<JarvisBriefingSlot>("midday");
  const [briefingsBySlot, setBriefingsBySlot] = useState<Partial<Record<JarvisBriefingSlot, JarvisBriefing | null>>>({});

  // Local override for freshly analyzed concordances
  const [analysisOverrides, setAnalysisOverrides] = useState<Record<string, JarvisAnalyzeResponse>>({});
  const [analyzingKey, setAnalyzingKey] = useState<string | null>(null);

  const overviewQuery = useQuery({
    queryKey: ["jarvis-overview", hours, selectedZone, minScoreFilter],
    queryFn: ({ signal }) =>
      api.getJarvisOverview({ hours, zone: selectedZone, min_score: minScoreFilter }, signal),
    refetchInterval: 60_000,
  });

  const overview = overviewQuery.data;
  const budget = overview?.budget;

  useEffect(() => {
    if (overview?.settings) {
      setSettingsForm(overview.settings);
    }
  }, [overview?.settings]);

  useEffect(() => {
    if (overview?.latest_briefings) {
      setBriefingsBySlot((prev) => ({
        midday: prev.midday ?? overview.latest_briefings.midday ?? null,
        evening: prev.evening ?? overview.latest_briefings.evening ?? null,
        manual: prev.manual ?? overview.latest_briefings.manual ?? null,
      }));
    }
  }, [overview?.latest_briefings]);

  const handleNavigateRef = useCallback(
    (sourceType: string, sourceId: number) => {
      navigateToJarvisRef(sourceType, sourceId, pushToast);
    },
    [pushToast]
  );

  // Correlate Stage A (0 token)
  const correlateMut = useMutation({
    mutationFn: () => api.correlateJarvis(hours, false),
    onSuccess: (res) => {
      pushToast(
        `Corrélation Stage A (0 token) : ${res.concordances_count} concordance(s), ${res.critical_count} critique(s).`,
        "success"
      );
      queryClient.invalidateQueries({ queryKey: ["jarvis-overview"] });
      queryClient.invalidateQueries({ queryKey: ["jarvis-overview-rail"] });
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  // Update settings
  const saveSettingsMut = useMutation({
    mutationFn: (payload: Partial<JarvisSettings>) => api.updateJarvisSettings(payload),
    onSuccess: () => {
      pushToast("Paramètres Jarvis enregistrés.", "success");
      setSettingsOpen(false);
      queryClient.invalidateQueries({ queryKey: ["jarvis-overview"] });
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  // Query copilot
  const queryMut = useMutation({
    mutationFn: (payload: { q: string; zoneId?: string | null; forceRefresh?: boolean }) =>
      api.queryJarvis({
        question: payload.q,
        zone_id: payload.zoneId !== undefined ? payload.zoneId : selectedZone === "all" ? null : selectedZone,
        hours,
        force_refresh: payload.forceRefresh,
      }),
    onSuccess: (res) => {
      setQueryError(null);
      setQueryResult(res);
      queryClient.invalidateQueries({ queryKey: ["jarvis-overview"] });
    },
    onError: (err) => {
      const msg = err instanceof ApiError ? err.message : err instanceof Error ? err.message : "Erreur requête Jarvis.";
      setQueryError(msg);
      pushToast(msg, "error");
    },
  });

  // Generate briefing
  const briefingMut = useMutation({
    mutationFn: ({ slot, forceRefresh }: { slot: JarvisBriefingSlot; forceRefresh: boolean }) =>
      api.generateJarvisBriefing(slot, hours === 48 ? 24 : (hours as 6 | 12 | 24), forceRefresh),
    onSuccess: (res, vars) => {
      setBriefingsBySlot((prev) => ({ ...prev, [vars.slot]: res }));
      pushToast(
        res.llm_used
          ? `Briefing ${vars.slot} généré via Jarvis.`
          : `Briefing ${vars.slot} généré en mode déterministe (0 token).`,
        "success"
      );
      queryClient.invalidateQueries({ queryKey: ["jarvis-overview"] });
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  // Analyze concordance
  const analyzeMut = useMutation({
    mutationFn: ({ key, forceRefresh }: { key: string; forceRefresh: boolean }) => {
      setAnalyzingKey(key);
      return api.analyzeJarvisConcordance(key, forceRefresh);
    },
    onSuccess: (res) => {
      setAnalysisOverrides((prev) => ({ ...prev, [res.concordance_key]: res }));
      pushToast(
        res.llm_used
          ? "Analyse Jarvis terminée et sourcée."
          : "Repli déterministe (0 token) appliqué.",
        res.llm_used ? "success" : "info"
      );
      queryClient.invalidateQueries({ queryKey: ["jarvis-overview"] });
    },
    onError: (e: Error) => pushToast(e.message, "error"),
    onSettled: () => setAnalyzingKey(null),
  });

  // Patch concordance status
  const statusMut = useMutation({
    mutationFn: ({ key, status }: { key: string; status: JarvisConcordanceStatus }) =>
      api.updateJarvisConcordanceStatus(key, status),
    onSuccess: (res) => {
      pushToast(`Concordance passée en statut « ${res.new_status} ».`, "info");
      queryClient.invalidateQueries({ queryKey: ["jarvis-overview"] });
      queryClient.invalidateQueries({ queryKey: ["jarvis-overview-rail"] });
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  // Merge canonical 7 zones with API data
  const zones = useMemo<Array<JarvisZoneSummary & { hint: string }>>(() => {
    const apiMap = new Map<string, JarvisZoneSummary>();
    for (const z of overview?.zones ?? []) {
      apiMap.set(z.zone_id, z);
    }
    return CANONICAL_ZONES.map((cz) => {
      const hit = apiMap.get(cz.zone_id);
      return {
        zone_id: cz.zone_id,
        zone_label: hit?.zone_label || cz.zone_label,
        concordances_count: hit?.concordances_count ?? 0,
        critical_count: hit?.critical_count ?? 0,
        high_count: hit?.high_count ?? 0,
        max_score: hit?.max_score ?? 0,
        active_fluxes: hit?.active_fluxes ?? [],
        latest_seen_at: hit?.latest_seen_at ?? null,
        hint: cz.hint,
      };
    });
  }, [overview?.zones]);

  // Filter and sort concordances
  const concordances = useMemo<JarvisConcordance[]>(() => {
    const raw = overview?.concordances ?? [];
    return raw
      .filter((c) => {
        if (selectedZone !== "all" && c.zone_id !== selectedZone) return false;
        if (statusFilter !== "all" && c.status !== statusFilter) return false;
        if (c.threat_score < minScoreFilter) return false;
        return true;
      })
      .slice()
      .sort((a, b) => b.threat_score - a.threat_score);
  }, [overview?.concordances, selectedZone, statusFilter, minScoreFilter]);

  const activeBriefing =
    briefingsBySlot[briefingSlot] ?? overview?.latest_briefings?.[briefingSlot] ?? null;

  const monthlyBudget = budget?.monthly_budget_usd ?? settingsForm.monthly_budget_usd ?? 3.0;
  const monthlySpent = budget?.monthly_spent_usd ?? 0;
  const monthlyPct = Math.min(
    100,
    Math.max(0, budget?.monthly_pct ?? (monthlyBudget > 0 ? (monthlySpent / monthlyBudget) * 100 : 0))
  );

  const handleSubmitQuery = (e: React.FormEvent) => {
    e.preventDefault();
    const q = question.trim();
    if (!q) return;
    queryMut.mutate({ q });
  };

  return (
    <main className="flex-1 overflow-y-auto bg-[#111418] text-[#dce0e5]">
      <div className="max-w-[1480px] mx-auto p-4 space-y-4">
        {/* 1. HEADER & BARRE TÉLÉMÉTRIE / BUDGET */}
        <section className="ov-card rounded-md p-4 space-y-3">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="space-y-1 min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <span className="inline-flex h-7 w-7 items-center justify-center rounded-[4px] border border-[#4c90f0]/50 bg-[#162436] text-[#8abbff]">
                  <Bot className="h-4 w-4" aria-hidden="true" />
                </span>
                <h1 className="text-base font-bold tracking-tight text-[#f6f7f9]">
                  Mode Jarvis · Copilote Opérationnel SDAT Djibouti
                </h1>
                <span className="rounded-[3px] border border-[#2f343c] bg-[#111418] px-2 py-0.5 ov-mono text-[10px] text-slate-300">
                  Étage A (0 token) + Étage B ciblé
                </span>
              </div>
              <p className="text-xs text-slate-400">
                Concordance continue multi-flux (Presse/RSS, SOCMINT Facebook, Cyber/IOC `.dj`, Diff Pages/PDF) sur les 7 corridors critiques · Rétention stricte 48h.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {/* Fenêtre temporelle */}
              <div
                role="group"
                aria-label="Fenêtre temporelle Jarvis"
                className="inline-flex rounded-[4px] border border-[#2f343c] bg-[#111418] p-0.5 ov-tabular"
              >
                {WINDOW_OPTIONS.map((opt) => {
                  const active = hours === opt;
                  return (
                    <button
                      key={opt}
                      type="button"
                      aria-pressed={active}
                      onClick={() => setHours(opt)}
                      className={`rounded-[3px] px-2.5 py-1 text-xs font-semibold transition-colors ${
                        active ? "bg-[#2d72d2] text-white" : "text-slate-300 hover:bg-[#252a31] hover:text-white"
                      }`}
                    >
                      {opt}h
                    </button>
                  );
                })}
              </div>

              <button
                type="button"
                disabled={correlateMut.isPending}
                onClick={() => correlateMut.mutate()}
                className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#4c90f0]/60 bg-[#2d72d2] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#215db0] disabled:opacity-50 transition-colors cursor-pointer"
              >
                {correlateMut.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                ) : (
                  <Zap className="h-3.5 w-3.5" aria-hidden="true" />
                )}
                Corréler maintenant (0 token)
              </button>

              <button
                type="button"
                aria-expanded={settingsOpen}
                onClick={() => setSettingsOpen((v) => !v)}
                className={`inline-flex items-center gap-1.5 rounded-[4px] border px-2.5 py-1.5 text-xs font-semibold transition-colors cursor-pointer ${
                  settingsOpen
                    ? "border-[#4c90f0] bg-[#162436] text-[#8abbff]"
                    : "border-[#2f343c] bg-[#252a31] text-slate-200 hover:border-[#404854]"
                }`}
              >
                <Settings2 className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Réglages</span>
                {settingsOpen ? (
                  <ChevronUp className="h-3 w-3" aria-hidden="true" />
                ) : (
                  <ChevronDown className="h-3 w-3" aria-hidden="true" />
                )}
              </button>
            </div>
          </div>

          {/* Barre télémétrie budget */}
          <div className="grid grid-cols-1 md:grid-cols-4 gap-3 pt-2 border-t border-[#252a31]">
            {/* Fournisseur & Modèle */}
            <div className="rounded-[4px] border border-[#2f343c] bg-[#111418] px-3 py-2 flex items-center justify-between gap-2">
              <div className="min-w-0">
                <div className="text-[10px] uppercase tracking-wider text-slate-400">
                  Moteur LLM actif
                </div>
                <div className="text-xs font-semibold text-slate-100 ov-mono truncate">
                  {budget?.provider && budget.provider !== "disabled"
                    ? `${budget.provider} · ${budget.model || "modèle"}`
                    : "Hors-ligne (0 token)"}
                </div>
              </div>
              <Cpu className="h-4 w-4 text-[#4c90f0] shrink-0" aria-hidden="true" />
            </div>

            {/* Jauge Budget Mensuel */}
            <div className="rounded-[4px] border border-[#2f343c] bg-[#111418] px-3 py-2 space-y-1.5">
              <div className="flex items-center justify-between text-[11px] ov-tabular">
                <span className="text-[10px] uppercase tracking-wider text-slate-400">
                  Budget mensuel
                </span>
                <span className="ov-mono font-semibold text-slate-100">
                  ${monthlySpent.toFixed(2)} / ${monthlyBudget.toFixed(2)}
                </span>
              </div>
              <div
                role="progressbar"
                aria-label="Consommation budget mensuel Jarvis"
                aria-valuenow={Math.round(monthlyPct)}
                aria-valuemin={0}
                aria-valuemax={100}
                className="h-1.5 w-full rounded-sm bg-[#252a31] overflow-hidden"
              >
                <div
                  className={`h-full transition-all ${
                    monthlyPct >= 90
                      ? "bg-[#cd4246]"
                      : monthlyPct >= 65
                        ? "bg-[#ec9a3c]"
                        : "bg-[#32a467]"
                  }`}
                  style={{ width: `${monthlyPct}%` }}
                />
              </div>
            </div>

            {/* Appels du jour & Tokens */}
            <div className="rounded-[4px] border border-[#2f343c] bg-[#111418] px-3 py-2 flex items-center justify-between gap-2 ov-tabular">
              <div>
                <div className="text-[10px] uppercase tracking-wider text-slate-400">
                  Appels jour · Cap ${budget?.daily_soft_cap_usd?.toFixed(2) ?? "0.12"}
                </div>
                <div className="text-xs font-semibold text-slate-100 ov-mono">
                  {budget?.daily_calls ?? 0} / {budget?.daily_max_calls ?? 20} appels
                  <span className="text-slate-400 font-normal">
                    {" "}
                    (${(budget?.daily_spent_usd ?? 0).toFixed(3)})
                  </span>
                </div>
              </div>
              <Activity className="h-4 w-4 text-emerald-400 shrink-0" aria-hidden="true" />
            </div>

            {/* Circuit-Breaker */}
            <div className="rounded-[4px] border border-[#2f343c] bg-[#111418] px-3 py-2 flex items-center justify-between gap-2">
              <div className="min-w-0">
                <div className="text-[10px] uppercase tracking-wider text-slate-400">
                  Garde-fou Circuit-Breaker
                </div>
                <div className="flex items-center gap-1.5 mt-0.5">
                  {budget?.sovereign_strict_mode ? (
                    <span className="inline-flex items-center gap-1 text-xs font-semibold text-amber-300">
                      <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                      Souverain Strict
                    </span>
                  ) : budget?.circuit_breaker_open ? (
                    <span className="inline-flex items-center gap-1 text-xs font-semibold text-rose-300 truncate">
                      <ShieldAlert className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                      Ouvert{budget.circuit_reason ? ` · ${budget.circuit_reason}` : ""}
                    </span>
                  ) : budget?.provider === "disabled" ? (
                    <span className="text-xs font-semibold text-slate-300">
                      Repli Déterministe
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-300">
                      <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                      Opérationnel
                    </span>
                  )}
                </div>
              </div>
              <span className="ov-mono text-[10px] text-slate-400 text-right shrink-0">
                {(budget?.total_input_tokens ?? 0) + (budget?.total_output_tokens ?? 0)} tok
              </span>
            </div>
          </div>

          {/* Panneau pliable Réglages Jarvis */}
          {settingsOpen && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                saveSettingsMut.mutate(settingsForm);
              }}
              className="rounded-[4px] border border-[#383e47] bg-[#111418] p-3.5 space-y-3"
            >
              <div className="flex items-center justify-between">
                <h2 className="text-xs font-bold uppercase tracking-wider text-slate-200">
                  Configuration Seuils, Budget &amp; Fenêtres EAT (UTC+3)
                </h2>
                <span className="text-[11px] text-slate-400">
                  Sauvegarde dans <code className="ov-mono text-[#8abbff]">PUT /api/jarvis/settings</code>
                </span>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5 text-xs">
                <label className="space-y-1">
                  <span className="block text-[10px] uppercase text-slate-400">Budget mois ($)</span>
                  <input
                    type="number"
                    step="0.1"
                    min="0.1"
                    value={settingsForm.monthly_budget_usd}
                    onChange={(e) =>
                      setSettingsForm((s) => ({ ...s, monthly_budget_usd: Number(e.target.value) }))
                    }
                    className="w-full rounded-[4px] border border-[#2f343c] bg-[#1c2127] px-2 py-1 ov-mono text-xs text-slate-100"
                  />
                </label>
                <label className="space-y-1">
                  <span className="block text-[10px] uppercase text-slate-400">Cap jour ($)</span>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    value={settingsForm.daily_soft_cap_usd}
                    onChange={(e) =>
                      setSettingsForm((s) => ({ ...s, daily_soft_cap_usd: Number(e.target.value) }))
                    }
                    className="w-full rounded-[4px] border border-[#2f343c] bg-[#1c2127] px-2 py-1 ov-mono text-xs text-slate-100"
                  />
                </label>
                <label className="space-y-1">
                  <span className="block text-[10px] uppercase text-slate-400">Max appels/jour</span>
                  <input
                    type="number"
                    min="1"
                    max="200"
                    value={settingsForm.daily_max_calls}
                    onChange={(e) =>
                      setSettingsForm((s) => ({ ...s, daily_max_calls: Number(e.target.value) }))
                    }
                    className="w-full rounded-[4px] border border-[#2f343c] bg-[#1c2127] px-2 py-1 ov-mono text-xs text-slate-100"
                  />
                </label>
                <label className="space-y-1">
                  <span className="block text-[10px] uppercase text-slate-400">Seuil auto-LLM</span>
                  <input
                    type="number"
                    min="40"
                    max="100"
                    value={settingsForm.auto_trigger_threshold}
                    onChange={(e) =>
                      setSettingsForm((s) => ({ ...s, auto_trigger_threshold: Number(e.target.value) }))
                    }
                    className="w-full rounded-[4px] border border-[#2f343c] bg-[#1c2127] px-2 py-1 ov-mono text-xs text-slate-100"
                  />
                </label>
                <label className="space-y-1">
                  <span className="block text-[10px] uppercase text-slate-400">Cooldown (min)</span>
                  <input
                    type="number"
                    min="1"
                    max="240"
                    value={settingsForm.min_auto_cooldown_minutes}
                    onChange={(e) =>
                      setSettingsForm((s) => ({
                        ...s,
                        min_auto_cooldown_minutes: Number(e.target.value),
                      }))
                    }
                    className="w-full rounded-[4px] border border-[#2f343c] bg-[#1c2127] px-2 py-1 ov-mono text-xs text-slate-100"
                  />
                </label>
                <div className="grid grid-cols-2 gap-1.5">
                  <label className="space-y-1">
                    <span className="block text-[10px] uppercase text-slate-400">Midi EAT</span>
                    <input
                      type="number"
                      min="0"
                      max="23"
                      value={settingsForm.midday_hour_eat}
                      onChange={(e) =>
                        setSettingsForm((s) => ({ ...s, midday_hour_eat: Number(e.target.value) }))
                      }
                      className="w-full rounded-[4px] border border-[#2f343c] bg-[#1c2127] px-2 py-1 ov-mono text-xs text-slate-100"
                    />
                  </label>
                  <label className="space-y-1">
                    <span className="block text-[10px] uppercase text-slate-400">Soir EAT</span>
                    <input
                      type="number"
                      min="0"
                      max="23"
                      value={settingsForm.evening_hour_eat}
                      onChange={(e) =>
                        setSettingsForm((s) => ({ ...s, evening_hour_eat: Number(e.target.value) }))
                      }
                      className="w-full rounded-[4px] border border-[#2f343c] bg-[#1c2127] px-2 py-1 ov-mono text-xs text-slate-100"
                    />
                  </label>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                <div className="flex flex-wrap items-center gap-4 text-xs text-slate-200">
                  <label className="inline-flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={settingsForm.auto_analyze_critical}
                      onChange={(e) =>
                        setSettingsForm((s) => ({ ...s, auto_analyze_critical: e.target.checked }))
                      }
                      className="accent-[#4c90f0]"
                    />
                    <span>Auto-analyse Stage B sur critiques (&ge; {settingsForm.auto_trigger_threshold})</span>
                  </label>
                  <label className="inline-flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={settingsForm.proactive_briefings_enabled}
                      onChange={(e) =>
                        setSettingsForm((s) => ({
                          ...s,
                          proactive_briefings_enabled: e.target.checked,
                        }))
                      }
                      className="accent-[#4c90f0]"
                    />
                    <span>Briefings proactifs 11h &amp; 18h EAT</span>
                  </label>
                </div>

                <button
                  type="submit"
                  disabled={saveSettingsMut.isPending}
                  className="rounded-[4px] bg-[#2d72d2] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#215db0] disabled:opacity-50"
                >
                  {saveSettingsMut.isPending ? "Enregistrement..." : "Enregistrer les réglages"}
                </button>
              </div>
            </form>
          )}
        </section>

        {/* 2. MATRICE DES 7 ZONES & CORRIDORS DJIBOUTI */}
        <section aria-label="Matrice des 7 zones Djibouti et corridors" className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-xs font-bold uppercase tracking-wider text-slate-300 flex items-center gap-2">
              <Globe className="h-3.5 w-3.5 text-[#4c90f0]" aria-hidden="true" />
              Matrice Tactique — 7 Zones Djibouti &amp; Frontières
            </h2>
            <button
              type="button"
              onClick={() => setSelectedZone("all")}
              aria-pressed={selectedZone === "all"}
              className={`rounded-[4px] border px-2.5 py-1 text-[11px] font-semibold transition-colors cursor-pointer ${
                selectedZone === "all"
                  ? "border-[#4c90f0] bg-[#162436] text-[#8abbff]"
                  : "border-[#2f343c] bg-[#1c2127] text-slate-300 hover:text-white"
              }`}
            >
              Toutes les zones ({overview?.concordances?.length ?? 0})
            </button>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-7 gap-2">
            {zones.map((z) => {
              const active = selectedZone === z.zone_id;
              const sev = getSeverityStyle(
                z.critical_count > 0 ? "critical" : z.max_score >= 55 ? "high" : z.max_score >= 35 ? "medium" : "low",
                z.max_score
              );
              return (
                <button
                  key={z.zone_id}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setSelectedZone(active ? "all" : z.zone_id)}
                  className={`text-left rounded-md border p-3 space-y-2 transition-colors cursor-pointer ${
                    active
                      ? "border-[#4c90f0] bg-[#162436]"
                      : "border-[#2f343c] bg-[#1c2127] hover:border-[#404854] hover:bg-[#20262d]"
                  }`}
                >
                  <div className="flex items-start justify-between gap-1.5">
                    <span className="text-xs font-bold text-[#f6f7f9] leading-snug">
                      {z.zone_label}
                    </span>
                    <span className={`ov-mono text-xs font-bold shrink-0 ${sev.scoreText}`}>
                      {z.max_score}
                    </span>
                  </div>

                  <div className="text-[10px] text-slate-400 leading-tight line-clamp-2">
                    {z.hint}
                  </div>

                  <div className="flex items-center justify-between gap-1 pt-1 border-t border-[#252a31] ov-tabular">
                    <span className="text-[11px] text-slate-300">
                      <strong className="text-white">{z.concordances_count}</strong> conc.
                    </span>
                    {z.critical_count > 0 && (
                      <span className="rounded-[3px] border border-rose-600/50 bg-rose-950/60 px-1.5 py-0.5 ov-mono text-[10px] font-bold text-rose-300">
                        {z.critical_count} crit.
                      </span>
                    )}
                  </div>

                  {z.active_fluxes && z.active_fluxes.length > 0 && (
                    <div className="flex flex-wrap gap-1">
                      {z.active_fluxes.map((fx) => {
                        const meta = FLUX_LABELS[fx];
                        return (
                          <span
                            key={fx}
                            className={`rounded-[2px] border px-1 py-0.2 text-[9px] font-medium ${
                              meta?.className ?? "border-[#2f343c] bg-[#111418] text-slate-300"
                            }`}
                          >
                            {meta?.label ?? fx}
                          </span>
                        );
                      })}
                    </div>
                  )}
                </button>
              );
            })}
          </div>
        </section>

        {/* 3. COPILOTE ANALYSTE & BRIEFINGS PROACTIFS (2 COLONNES SUR LARGE ÉCRAN) */}
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
          {/* COPILOTE ANALYSTE */}
          <section className="xl:col-span-7 ov-card rounded-md p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-xs font-bold uppercase tracking-wider text-slate-100 flex items-center gap-2">
                <Terminal className="h-4 w-4 text-[#4c90f0]" aria-hidden="true" />
                Copilote Analyste SDAT
              </h2>
              <span className="ov-mono text-[10px] text-slate-400">
                Périmètre : {selectedZone === "all" ? "Toutes zones" : selectedZone} · {hours}h
              </span>
            </div>

            <form onSubmit={handleSubmitQuery} className="flex gap-2">
              <label htmlFor="jarvis-copilot-input" className="sr-only">
                Question opérationnelle pour Jarvis
              </label>
              <input
                id="jarvis-copilot-input"
                type="text"
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="Interroger Jarvis sur les flux Djibouti, frontières, Bab el-Mandeb, surface .dj..."
                className="flex-1 rounded-[4px] border border-[#2f343c] bg-[#111418] px-3 py-2 text-xs text-[#f6f7f9] placeholder:text-slate-500 focus:border-[#4c90f0]"
              />
              <button
                type="submit"
                disabled={queryMut.isPending || !question.trim()}
                className="inline-flex items-center gap-1.5 rounded-[4px] bg-[#2d72d2] px-3.5 py-2 text-xs font-semibold text-white hover:bg-[#215db0] disabled:opacity-50 transition-colors cursor-pointer shrink-0"
              >
                {queryMut.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                ) : (
                  <Send className="h-3.5 w-3.5" aria-hidden="true" />
                )}
                Interroger
              </button>
            </form>

            {/* Suggestions rapides */}
            <div className="flex flex-wrap gap-1.5">
              {QUICK_PROMPTS.map((qp) => (
                <button
                  key={qp.label}
                  type="button"
                  disabled={queryMut.isPending}
                  onClick={() => {
                    setQuestion(qp.question);
                    queryMut.mutate({ q: qp.question, zoneId: qp.zoneId ?? null });
                  }}
                  className="rounded-[3px] border border-[#2f343c] bg-[#111418] px-2 py-1 text-[11px] text-slate-300 hover:border-[#4c90f0] hover:text-white transition-colors cursor-pointer"
                >
                  {qp.label}
                </button>
              ))}
            </div>

            {queryError && (
              <div
                role="alert"
                className="rounded-[4px] border border-rose-600/50 bg-rose-950/40 px-3 py-2 text-xs text-rose-200"
              >
                {queryError}
              </div>
            )}

            {queryResult && (
              <div className="rounded-[4px] border border-[#2f343c] bg-[#111418] p-3.5 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#252a31] pb-2">
                  <ProvenanceBadge
                    llmUsed={queryResult.llm_used}
                    cached={queryResult.cached}
                    provider={queryResult.provider}
                    model={queryResult.model}
                    fallbackReason={queryResult.fallback_reason}
                  />
                  <button
                    type="button"
                    disabled={queryMut.isPending}
                    onClick={() =>
                      queryMut.mutate({
                        q: queryResult.question || question,
                        forceRefresh: true,
                      })
                    }
                    className="inline-flex items-center gap-1 rounded-[3px] border border-[#2f343c] bg-[#1c2127] px-2 py-0.5 text-[10px] text-slate-300 hover:border-[#4c90f0] hover:text-white"
                  >
                    <RefreshCw className="h-2.5 w-2.5" aria-hidden="true" />
                    Forcer ré-analyse
                  </button>
                </div>

                {queryResult.stripped_citations_count > 0 && (
                  <div className="flex items-center gap-1.5 rounded-[3px] border border-amber-600/45 bg-amber-950/35 px-2.5 py-1.5 text-[11px] text-amber-200">
                    <AlertTriangle className="h-3.5 w-3.5 text-amber-400 shrink-0" aria-hidden="true" />
                    <span>
                      {queryResult.stripped_citations_count} citation(s) non vérifiée(s) filtrée(s) post-LLM.
                    </span>
                  </div>
                )}

                <p className="text-xs leading-relaxed text-slate-100 whitespace-pre-line">
                  <JarvisCitedText text={queryResult.answer} onNavigate={handleNavigateRef} />
                </p>

                {queryResult.key_findings && queryResult.key_findings.length > 0 && (
                  <ul className="space-y-1 border-t border-[#252a31] pt-2">
                    {queryResult.key_findings.map((kf, idx) => (
                      <li key={idx} className="text-xs text-slate-200 flex items-start gap-2">
                        <span className="ov-mono text-[10px] text-[#4c90f0] mt-0.5">▪</span>
                        <span>
                          <JarvisCitedText text={kf} onNavigate={handleNavigateRef} />
                        </span>
                      </li>
                    ))}
                  </ul>
                )}

                {queryResult.confidence_note && (
                  <div className="text-[11px] text-slate-400 italic">
                    {queryResult.confidence_note}
                  </div>
                )}

                <VerifiedSourcePills
                  verifiedSources={queryResult.verified_sources}
                  rawRefs={queryResult.cited_refs}
                  onNavigate={handleNavigateRef}
                />
              </div>
            )}
          </section>

          {/* BRIEFINGS PROACTIFS MI-JOURNÉE (12H) & SOIRÉE */}
          <section className="xl:col-span-5 ov-card rounded-md p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-xs font-bold uppercase tracking-wider text-slate-100 flex items-center gap-2">
                <FileText className="h-4 w-4 text-[#4c90f0]" aria-hidden="true" />
                Briefings Proactifs SDAT
              </h2>

              <div role="tablist" aria-label="Créneaux de briefing Jarvis" className="inline-flex rounded-[4px] border border-[#2f343c] bg-[#111418] p-0.5">
                {(
                  [
                    { id: "midday", label: "Mi-Journée (12h)" },
                    { id: "evening", label: "Soirée" },
                    { id: "manual", label: "Manuel" },
                  ] as const
                ).map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    role="tab"
                    aria-selected={briefingSlot === t.id}
                    onClick={() => setBriefingSlot(t.id)}
                    className={`rounded-[3px] px-2.5 py-1 text-[11px] font-semibold transition-colors cursor-pointer ${
                      briefingSlot === t.id
                        ? "bg-[#2d72d2] text-white"
                        : "text-slate-300 hover:text-white"
                    }`}
                  >
                    {t.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-[11px] text-slate-400">
                Pré-revue EAT ({settingsForm.midday_hour_eat}h / {settingsForm.evening_hour_eat}h) · Idempotence journalière
              </span>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={briefingMut.isPending}
                  onClick={() => briefingMut.mutate({ slot: briefingSlot, forceRefresh: false })}
                  className="inline-flex items-center gap-1 rounded-[4px] border border-[#4c90f0]/60 bg-[#2d72d2] px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-[#215db0] disabled:opacity-50 cursor-pointer"
                >
                  {briefingMut.isPending ? (
                    <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                  ) : (
                    <Sparkles className="h-3 w-3" aria-hidden="true" />
                  )}
                  Générer
                </button>
                <button
                  type="button"
                  disabled={briefingMut.isPending}
                  onClick={() => briefingMut.mutate({ slot: briefingSlot, forceRefresh: true })}
                  title="Actualiser ce briefing"
                  className="inline-flex items-center gap-1 rounded-[4px] border border-[#2f343c] bg-[#252a31] px-2 py-1 text-[11px] font-semibold text-slate-200 hover:border-[#4c90f0] disabled:opacity-50 cursor-pointer"
                >
                  <RefreshCw className="h-3 w-3" aria-hidden="true" />
                  Actualiser
                </button>
              </div>
            </div>

            {activeBriefing ? (
              <div className="rounded-[4px] border border-[#2f343c] bg-[#111418] p-3.5 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <ProvenanceBadge
                    llmUsed={activeBriefing.llm_used}
                    cached={activeBriefing.cached}
                    provider={activeBriefing.provider}
                    model={activeBriefing.model}
                    fallbackReason={activeBriefing.fallback_reason}
                  />
                  <span className="ov-mono text-[10px] text-slate-400">
                    {activeBriefing.briefing_date_eat} · {activeBriefing.window_hours}h
                  </span>
                </div>

                {activeBriefing.stripped_citations_count > 0 && (
                  <div className="flex items-center gap-1.5 rounded-[3px] border border-amber-600/45 bg-amber-950/35 px-2.5 py-1 text-[11px] text-amber-200">
                    <AlertTriangle className="h-3 w-3 text-amber-400 shrink-0" aria-hidden="true" />
                    <span>
                      {activeBriefing.stripped_citations_count} citation(s) filtrée(s).
                    </span>
                  </div>
                )}

                <h3 className="text-xs font-bold text-white">{activeBriefing.headline}</h3>
                <p className="text-xs leading-relaxed text-slate-200 whitespace-pre-line">
                  <JarvisCitedText
                    text={activeBriefing.executive_brief}
                    onNavigate={handleNavigateRef}
                  />
                </p>

                {activeBriefing.priority_zones && activeBriefing.priority_zones.length > 0 && (
                  <div className="flex flex-wrap gap-1">
                    {activeBriefing.priority_zones.map((pz, idx) => (
                      <span
                        key={idx}
                        className="rounded-[3px] border border-rose-600/45 bg-rose-950/40 px-1.5 py-0.5 text-[10px] font-semibold text-rose-200"
                      >
                        {pz}
                      </span>
                    ))}
                  </div>
                )}

                {activeBriefing.watchpoints_next_12h &&
                  activeBriefing.watchpoints_next_12h.length > 0 && (
                    <div className="border-t border-[#252a31] pt-2 space-y-1">
                      <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                        Points de vigilance 12h
                      </div>
                      <ul className="space-y-1">
                        {activeBriefing.watchpoints_next_12h.map((wp, idx) => (
                          <li key={idx} className="text-xs text-slate-300 flex items-start gap-1.5">
                            <span className="text-[#4c90f0]">•</span>
                            <span>
                              <JarvisCitedText text={wp} onNavigate={handleNavigateRef} />
                            </span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                <VerifiedSourcePills
                  verifiedSources={activeBriefing.verified_sources}
                  rawRefs={activeBriefing.cited_refs}
                  onNavigate={handleNavigateRef}
                />
              </div>
            ) : (
              <div className="rounded-[4px] border border-dashed border-[#2f343c] bg-[#111418] p-5 text-center text-xs text-slate-400">
                Aucun briefing « {briefingSlot} » en cache sur les dernières 48h. Cliquez sur{" "}
                <strong className="text-slate-200">Générer</strong> pour préparer la revue.
              </div>
            )}
          </section>
        </div>

        {/* 4. FLUX DES CONCORDANCES MULTI-SOURCES */}
        <section className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-xs font-bold uppercase tracking-wider text-slate-200 flex items-center gap-2">
              <Layers className="h-4 w-4 text-[#4c90f0]" aria-hidden="true" />
              Concordances Multi-Sources ({concordances.length})
            </h2>

            <div className="flex flex-wrap items-center gap-2">
              <div className="inline-flex rounded-[4px] border border-[#2f343c] bg-[#1c2127] p-0.5 text-[11px]">
                {(
                  [
                    { id: "active", label: "Actives" },
                    { id: "acknowledged", label: "Acquittées" },
                    { id: "dismissed", label: "Écartées" },
                    { id: "all", label: "Toutes" },
                  ] as const
                ).map((st) => (
                  <button
                    key={st.id}
                    type="button"
                    onClick={() => setStatusFilter(st.id)}
                    className={`rounded-[3px] px-2.5 py-1 font-medium transition-colors cursor-pointer ${
                      statusFilter === st.id
                        ? "bg-[#252a31] text-white"
                        : "text-slate-400 hover:text-white"
                    }`}
                  >
                    {st.label}
                  </button>
                ))}
              </div>

              <div className="inline-flex rounded-[4px] border border-[#2f343c] bg-[#1c2127] p-0.5 text-[11px] ov-tabular">
                {[
                  { min: 0, label: "Tous scores" },
                  { min: 55, label: "≥ 55" },
                  { min: 75, label: "≥ 75 Critiques" },
                ].map((opt) => (
                  <button
                    key={opt.min}
                    type="button"
                    onClick={() => setMinScoreFilter(opt.min)}
                    className={`rounded-[3px] px-2 py-1 font-medium transition-colors cursor-pointer ${
                      minScoreFilter === opt.min
                        ? "bg-[#2d72d2] text-white"
                        : "text-slate-400 hover:text-white"
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {overviewQuery.isLoading ? (
            <div className="space-y-3" aria-busy="true">
              <div className="h-28 animate-pulse rounded-md border border-[#2f343c] bg-[#1c2127]" />
              <div className="h-28 animate-pulse rounded-md border border-[#2f343c] bg-[#1c2127]" />
            </div>
          ) : concordances.length === 0 ? (
            <div className="ov-card rounded-md p-6 text-center space-y-2">
              <Radio className="h-5 w-5 text-slate-400 mx-auto" aria-hidden="true" />
              <p className="text-xs text-slate-300">
                Aucune concordance active ne correspond aux filtres courants.
              </p>
              <button
                type="button"
                onClick={() => correlateMut.mutate()}
                className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#2f343c] bg-[#252a31] px-3 py-1.5 text-xs font-semibold text-slate-200 hover:border-[#4c90f0]"
              >
                <Zap className="h-3.5 w-3.5 text-[#4c90f0]" aria-hidden="true" />
                Lancer Stage A (0 token)
              </button>
            </div>
          ) : (
            <div className="space-y-3">
              {concordances.map((conc) => {
                const sev = getSeverityStyle(conc.severity, conc.threat_score);
                const override = analysisOverrides[conc.concordance_key];
                const aiAnalysis = override?.analysis ?? conc.ai_analysis ?? null;
                const verifiedSources = override?.verified_sources ?? conc.verified_sources;
                const isAnalyzingThis = analyzingKey === conc.concordance_key && analyzeMut.isPending;

                return (
                  <article
                    key={conc.concordance_key}
                    className={`ov-card rounded-md p-4 space-y-3 ${sev.borderAccent}`}
                  >
                    {/* Header concordance */}
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="space-y-1 min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span
                            className={`rounded-[3px] border px-1.5 py-0.5 ov-mono text-[10px] font-bold ${sev.badge}`}
                          >
                            {sev.label} · {conc.threat_score}/100
                          </span>
                          <span className="rounded-[3px] border border-[#2f343c] bg-[#111418] px-2 py-0.5 text-[10px] font-semibold text-slate-200">
                            {conc.zone_label}
                          </span>
                          <span className="ov-mono text-[10px] text-slate-400">
                            {conc.threat_type}
                          </span>
                          {conc.status !== "active" && (
                            <span className="rounded-[3px] border border-[#383e47] bg-[#252a31] px-1.5 py-0.5 text-[10px] text-slate-300">
                              {conc.status === "acknowledged" ? "Acquittée" : "Écartée"}
                            </span>
                          )}
                        </div>
                        <h3 className="text-sm font-bold text-[#f6f7f9]">{conc.title}</h3>
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                        <button
                          type="button"
                          disabled={isAnalyzingThis}
                          onClick={() =>
                            analyzeMut.mutate({
                              key: conc.concordance_key,
                              forceRefresh: Boolean(aiAnalysis),
                            })
                          }
                          className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#4c90f0]/60 bg-[#2d72d2] px-2.5 py-1 text-xs font-semibold text-white hover:bg-[#215db0] disabled:opacity-50 transition-colors cursor-pointer"
                        >
                          {isAnalyzingThis ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                          ) : (
                            <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                          )}
                          {aiAnalysis ? "Ré-analyser avec Jarvis" : "Analyser avec Jarvis"}
                        </button>

                        {conc.status !== "acknowledged" && (
                          <button
                            type="button"
                            disabled={statusMut.isPending}
                            onClick={() =>
                              statusMut.mutate({
                                key: conc.concordance_key,
                                status: "acknowledged",
                              })
                            }
                            title="Acquitter cette concordance"
                            className="inline-flex items-center gap-1 rounded-[4px] border border-[#2f343c] bg-[#252a31] px-2 py-1 text-xs text-slate-200 hover:border-emerald-500/60 hover:text-emerald-300 cursor-pointer"
                          >
                            <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>Acquitter</span>
                          </button>
                        )}

                        {conc.status !== "dismissed" ? (
                          <button
                            type="button"
                            disabled={statusMut.isPending}
                            onClick={() =>
                              statusMut.mutate({
                                key: conc.concordance_key,
                                status: "dismissed",
                              })
                            }
                            title="Écarter cette concordance"
                            className="inline-flex items-center gap-1 rounded-[4px] border border-[#2f343c] bg-[#252a31] px-2 py-1 text-xs text-slate-300 hover:border-rose-500/60 hover:text-rose-300 cursor-pointer"
                          >
                            <EyeOff className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>Écarter</span>
                          </button>
                        ) : (
                          <button
                            type="button"
                            disabled={statusMut.isPending}
                            onClick={() =>
                              statusMut.mutate({
                                key: conc.concordance_key,
                                status: "active",
                              })
                            }
                            className="inline-flex items-center gap-1 rounded-[4px] border border-[#2f343c] bg-[#252a31] px-2 py-1 text-xs text-slate-300 hover:border-[#4c90f0] cursor-pointer"
                          >
                            Réactiver
                          </button>
                        )}
                      </div>
                    </div>

                    {/* Flux croisés, entités & horodatage */}
                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                      <div className="flex flex-wrap items-center gap-1.5">
                        {conc.flux_types.map((fx) => {
                          const meta = FLUX_LABELS[fx];
                          return (
                            <span
                              key={fx}
                              className={`rounded-[3px] border px-1.5 py-0.5 text-[10px] font-semibold ${
                                meta?.className ?? "border-[#2f343c] bg-[#111418] text-slate-300"
                              }`}
                            >
                              {meta?.label ?? fx}
                            </span>
                          );
                        })}
                        {conc.entities.map((ent) => (
                          <span
                            key={ent}
                            className="rounded-[3px] border border-[#2f343c] bg-[#111418] px-1.5 py-0.5 text-[10px] text-slate-300"
                          >
                            {ent}
                          </span>
                        ))}
                      </div>
                      <span className="ov-mono text-[10px] text-slate-400">
                        Vu {formatRelativeTime(conc.last_seen_at)} · {conc.concordance_key}
                      </span>
                    </div>

                    {/* Synthèse déterministe Stage A */}
                    <p className="text-xs leading-relaxed text-slate-200">
                      <JarvisCitedText
                        text={conc.summary_deterministic}
                        onNavigate={handleNavigateRef}
                      />
                    </p>

                    {/* Analyse Stage B si disponible */}
                    {aiAnalysis && (
                      <div className="rounded-[4px] border border-[#4c90f0]/35 bg-[#111418] p-3.5 space-y-2.5">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="text-[10px] font-bold uppercase tracking-wider text-[#8abbff]">
                            Synthèse Jarvis Stage B
                          </span>
                          <ProvenanceBadge
                            llmUsed={override ? override.llm_used : conc.llm_analyzed}
                            cached={override?.cached}
                            provider={override?.provider}
                            model={override?.model}
                            fallbackReason={override?.fallback_reason}
                          />
                        </div>

                        {override && override.stripped_citations_count > 0 && (
                          <div className="flex items-center gap-1.5 rounded-[3px] border border-amber-600/45 bg-amber-950/35 px-2.5 py-1 text-[11px] text-amber-200">
                            <AlertTriangle className="h-3 w-3 text-amber-400 shrink-0" aria-hidden="true" />
                            <span>
                              {override.stripped_citations_count} citation(s) filtrée(s).
                            </span>
                          </div>
                        )}

                        <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5 text-xs">
                          <div className="rounded-[4px] border border-[#252a31] bg-[#1c2127] p-2.5 space-y-1">
                            <div className="text-[10px] font-bold uppercase text-rose-300">
                              Évaluation menace
                            </div>
                            <p className="text-slate-200 leading-relaxed">
                              <JarvisCitedText
                                text={aiAnalysis.threat_assessment}
                                onNavigate={handleNavigateRef}
                              />
                            </p>
                          </div>
                          <div className="rounded-[4px] border border-[#252a31] bg-[#1c2127] p-2.5 space-y-1">
                            <div className="text-[10px] font-bold uppercase text-amber-300">
                              Impact zone / corridor
                            </div>
                            <p className="text-slate-200 leading-relaxed">
                              <JarvisCitedText
                                text={aiAnalysis.zone_impact}
                                onNavigate={handleNavigateRef}
                              />
                            </p>
                          </div>
                          <div className="rounded-[4px] border border-[#252a31] bg-[#1c2127] p-2.5 space-y-1">
                            <div className="text-[10px] font-bold uppercase text-[#8abbff]">
                              Synthèse multi-flux
                            </div>
                            <p className="text-slate-200 leading-relaxed">
                              <JarvisCitedText
                                text={aiAnalysis.cross_flux_synthesis}
                                onNavigate={handleNavigateRef}
                              />
                            </p>
                          </div>
                        </div>

                        {aiAnalysis.recommended_actions &&
                          aiAnalysis.recommended_actions.length > 0 && (
                            <div className="space-y-1">
                              <div className="text-[10px] font-bold uppercase text-emerald-300">
                                Actions SDAT recommandées
                              </div>
                              <ul className="space-y-1">
                                {aiAnalysis.recommended_actions.map((act, idx) => (
                                  <li
                                    key={idx}
                                    className="text-xs text-slate-200 flex items-start gap-1.5"
                                  >
                                    <span className="text-emerald-400">→</span>
                                    <span>
                                      <JarvisCitedText text={act} onNavigate={handleNavigateRef} />
                                    </span>
                                  </li>
                                ))}
                              </ul>
                            </div>
                          )}
                      </div>
                    )}

                    {/* Sources vérifiées / Liens profonds */}
                    <VerifiedSourcePills
                      verifiedSources={verifiedSources}
                      rawRefs={conc.source_refs}
                      onNavigate={handleNavigateRef}
                    />
                  </article>
                );
              })}
            </div>
          )}
        </section>
      </div>
    </main>
  );
}
