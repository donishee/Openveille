import { Fragment, useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  Bot,
  CheckCircle2,
  ChevronRight,
  Cpu,
  EyeOff,
  FileText,
  Loader2,
  Lock,
  MessageSquare,
  Radio,
  RefreshCw,
  Send,
  Settings2,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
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
import { ModalDialog } from "../ui/ModalDialog";

type JarvisTabId = "threats" | "copilot" | "briefings";

const WINDOW_OPTIONS: JarvisWindowHours[] = [6, 12, 24, 48];

const CANONICAL_ZONES: Array<{
  zone_id: string;
  short_label: string;
  full_label: string;
  hint: string;
  ring: 1 | 2 | 3;
}> = [
  {
    zone_id: "djibouti_interieur",
    short_label: "Djibouti",
    full_label: "Djibouti — Territoire National & Sécurité Intérieure",
    hint: "Djibouti-Ville · Balbala · Douanes · Obock · Tadjourah · Dikhil · SOCMINT",
    ring: 1,
  },
  {
    zone_id: "ports_bases_djibouti",
    short_label: "Ports & Bases",
    full_label: "Ports, Infrastructures Vitales & Bases (Djibouti)",
    hint: "Doraleh · Damerjog · Camp Lemonnier · BA 188 · Câbles · Énergie",
    ring: 1,
  },
  {
    zone_id: "cyber_surface_dj",
    short_label: "Cyber .dj",
    full_label: "Surface Cyber .dj & Infrastructures Critiques",
    hint: "Lookalike .dj · CVE KEV · IOCs qualifiés",
    ring: 1,
  },
  {
    zone_id: "corridor_ethiopie",
    short_label: "Éthiopie",
    full_label: "Corridor Éthiopie (Galafi · Guelileh)",
    hint: "Addis–Djibouti · Galafi · Guelileh · Afar",
    ring: 2,
  },
  {
    zone_id: "frontiere_somalie_somaliland",
    short_label: "Somalie",
    full_label: "Frontière Somalie & Somaliland (Loyada · Zeila)",
    hint: "Loyada · Zeila · Awdal · Berbera · Al-Shabaab",
    ring: 2,
  },
  {
    zone_id: "frontiere_erythree",
    short_label: "Érythrée",
    full_label: "Frontière Érythrée (Ras Doumeira · Assab)",
    hint: "Ras Doumeira · Assab · Obock nord",
    ring: 2,
  },
  {
    zone_id: "maritime_mer_rouge_yemen",
    short_label: "Mer Rouge",
    full_label: "Mer Rouge, Bab el-Mandeb & Yémen",
    hint: "Bab el-Mandeb · Golfe d'Aden · Houthis · Câbles sous-marins",
    ring: 3,
  },
  {
    zone_id: "terrorisme_trafics_desinfo",
    short_label: "Terrorisme",
    full_label: "Terrorisme, Trafics & Désinformation",
    hint: "Contrebande · Passeurs · Cellules · Désinformation",
    ring: 3,
  },
];

const ZONE_SHORT_BY_ID = new Map(CANONICAL_ZONES.map((z) => [z.zone_id, z.short_label]));
const ZONE_FULL_BY_ID = new Map(CANONICAL_ZONES.map((z) => [z.zone_id, z.full_label]));
const ZONE_RING_BY_ID = new Map(CANONICAL_ZONES.map((z) => [z.zone_id, z.ring]));

const RING_BADGE_META: Record<number, { label: string; className: string }> = {
  1: { label: "Djibouti", className: "border-[#4c90f0]/50 bg-[#162436] text-[#8abbff]" },
  2: { label: "Frontière", className: "border-amber-600/45 bg-amber-950/35 text-amber-300" },
  3: { label: "Périphérie", className: "border-[#383e47] bg-[#1e232a] text-slate-400" },
};

const QUICK_PROMPTS: Array<{ label: string; question: string; zoneId?: string }> = [
  {
    label: "Situation Djibouti",
    question:
      "Quelles sont les menaces directes, signaux sécurité intérieure, douanes, ports ou SOCMINT concernant Djibouti sur les dernières 24h ?",
    zoneId: "djibouti_interieur",
  },
  {
    label: "Galafi / Éthiopie",
    question:
      "Quelle est la situation sur le corridor Galafi / Guelileh et les risques de débordement depuis l'Éthiopie ?",
    zoneId: "corridor_ethiopie",
  },
  {
    label: "Mer Rouge & Bab el-Mandeb",
    question:
      "Quels incidents maritimes, menaces Houthis ou risques câbles sous-marins menacent les approches de Djibouti ?",
    zoneId: "maritime_mer_rouge_yemen",
  },
  {
    label: "Surface Cyber .dj",
    question:
      "Quelles alertes critiques visent la surface .dj, les domaines institutionnels ou notre parc ?",
    zoneId: "cyber_surface_dj",
  },
];

const FLUX_LABELS: Record<string, string> = {
  article: "Presse",
  socmint_fb: "Facebook",
  cyber: "Cyber",
  page_diff: "Diff Page",
};

const FALLBACK_REASON_LABELS: Record<string, string> = {
  budget_exhausted: "Plafond mensuel atteint",
  daily_cap: "Plafond journalier atteint",
  ai_disabled: "IA désactivée",
  sovereign_strict: "Mode Souverain Strict",
  cooldown: "Cooldown actif",
  provider_error: "Fournisseur IA indisponible",
};

function getSeverityMeta(severity: string, score: number): {
  label: string;
  dot: string;
  badge: string;
  scoreText: string;
} {
  if (severity === "critical" || score >= 75) {
    return {
      label: "Critique",
      dot: "bg-[#cd4246]",
      badge: "border-rose-600/50 bg-rose-950/50 text-rose-300",
      scoreText: "text-rose-400",
    };
  }
  if (severity === "high" || score >= 55) {
    return {
      label: "Élevée",
      dot: "bg-[#ec9a3c]",
      badge: "border-amber-600/50 bg-amber-950/45 text-amber-300",
      scoreText: "text-amber-400",
    };
  }
  if (severity === "medium" || score >= 35) {
    return {
      label: "Moyenne",
      dot: "bg-[#4c90f0]",
      badge: "border-[#4c90f0]/45 bg-[#162436] text-[#8abbff]",
      scoreText: "text-[#8abbff]",
    };
  }
  return {
    label: "Faible",
    dot: "bg-slate-500",
    badge: "border-[#383e47] bg-[#252a31] text-slate-300",
    scoreText: "text-slate-400",
  };
}

function parseSourceRefToken(
  rawRef: string
): { refId: string; sourceType: string; sourceId: number } | null {
  const clean = rawRef.trim().replace(/^\[|\]$/g, "");
  const hashMatch = clean.match(/^#(\d+)$/);
  if (hashMatch) {
    return {
      refId: `article:${hashMatch[1]}`,
      sourceType: "article",
      sourceId: Number(hashMatch[1]),
    };
  }
  const typedMatch = clean.match(
    /^(article|fb_post|fb_event|ioc|surface|advisory|threat_feed|diff):(\d+)$/
  );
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
  const pattern =
    /(\[(?:article|fb_post|fb_event|ioc|surface|advisory|threat_feed|diff):\d+\]|\[#\d+\])/g;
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
              className="mx-0.5 inline-flex items-center rounded-[3px] border border-[#4c90f0]/40 bg-[#4c90f0]/15 px-1.5 py-0.5 ov-mono text-[10px] font-semibold text-[#8abbff] hover:border-[#4c90f0] hover:bg-[#4c90f0]/30 hover:text-white transition-colors align-baseline cursor-pointer"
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

function ProvenanceTag({
  llmUsed,
  cached,
  model,
  fallbackReason,
}: {
  llmUsed: boolean;
  cached?: boolean;
  model?: string;
  fallbackReason?: string | null;
}) {
  const reasonLabel = fallbackReason
    ? FALLBACK_REASON_LABELS[fallbackReason] || fallbackReason
    : null;

  return (
    <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
      {llmUsed ? (
        <span className="inline-flex items-center gap-1 text-[#8abbff] ov-mono">
          <Sparkles className="h-3 w-3 text-[#4c90f0]" aria-hidden="true" />
          <span>{model || "IA"}</span>
        </span>
      ) : (
        <span className="inline-flex items-center gap-1 text-emerald-300 ov-mono">
          <Cpu className="h-3 w-3 text-emerald-400" aria-hidden="true" />
          <span>Local</span>
        </span>
      )}
      {cached && <span className="text-slate-500">· cache</span>}
      {!llmUsed && reasonLabel && <span className="text-amber-300/90">· {reasonLabel}</span>}
    </div>
  );
}

function VerifiedSourcesList({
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
    <div className="space-y-2">
      <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
        Sources vérifiées ({items.length})
      </h3>
      <div className="divide-y divide-[#20252d] rounded-[4px] border border-[#252a31] bg-[#161a20]">
        {items.map((src) => (
          <button
            key={src.ref_id}
            type="button"
            onClick={() => onNavigate(src.source_type, src.source_id)}
            aria-label={`Ouvrir la source ${src.ref_id}`}
            className="w-full flex items-center justify-between gap-3 px-3 py-2 text-left hover:bg-[#1e242d] transition-colors cursor-pointer group"
          >
            <div className="flex items-center gap-2.5 min-w-0">
              <span className="ov-mono text-[11px] font-semibold text-[#8abbff] shrink-0">
                {src.ref_id}
              </span>
              <span className="text-xs text-slate-200 truncate group-hover:text-white">
                {src.title}
              </span>
            </div>
            <div className="flex items-center gap-2 shrink-0 text-[11px] text-slate-400">
              {src.source_name && <span className="hidden sm:inline">{src.source_name}</span>}
              <ArrowUpRight
                className="h-3.5 w-3.5 text-slate-500 group-hover:text-[#8abbff] transition-colors"
                aria-hidden="true"
              />
            </div>
          </button>
        ))}
      </div>
    </div>
  );
}

export function JarvisCockpitView() {
  const pushToast = useDeskStore((s) => s.pushToast);
  const queryClient = useQueryClient();
  const tabIdPrefix = useId();
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);

  const [activeTab, setActiveTab] = useState<JarvisTabId>("threats");
  const [hours, setHours] = useState<JarvisWindowHours>(24);
  const [selectedZone, setSelectedZone] = useState<string>("all");
  const [ringFilter, setRingFilter] = useState<"all" | "1" | "2" | "3">("all");
  const [statusFilter, setStatusFilter] = useState<
    "active" | "all" | "acknowledged" | "dismissed"
  >("active");
  const [minScoreFilter, setMinScoreFilter] = useState<number>(0);
  const [selectedConcordanceKey, setSelectedConcordanceKey] = useState<string | null>(null);

  // Settings native <dialog> modal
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
  const [briefingsBySlot, setBriefingsBySlot] = useState<
    Partial<Record<JarvisBriefingSlot, JarvisBriefing | null>>
  >({});

  // Fresh Stage B analysis overrides
  const [analysisOverrides, setAnalysisOverrides] = useState<
    Record<string, JarvisAnalyzeResponse>
  >({});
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
        `${res.concordances_count} menace(s) corrélée(s), dont ${res.critical_count} critique(s).`,
        "success"
      );
      queryClient.invalidateQueries({ queryKey: ["jarvis-overview"] });
      queryClient.invalidateQueries({ queryKey: ["jarvis-overview-rail"] });
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  // Save settings
  const saveSettingsMut = useMutation({
    mutationFn: (payload: Partial<JarvisSettings>) => api.updateJarvisSettings(payload),
    onSuccess: () => {
      pushToast("Réglages Jarvis enregistrés.", "success");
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
        zone_id:
          payload.zoneId !== undefined
            ? payload.zoneId
            : selectedZone === "all"
              ? null
              : selectedZone,
        hours,
        force_refresh: payload.forceRefresh,
      }),
    onSuccess: (res) => {
      setQueryError(null);
      setQueryResult(res);
      queryClient.invalidateQueries({ queryKey: ["jarvis-overview"] });
    },
    onError: (err) => {
      const msg =
        err instanceof ApiError
          ? err.message
          : err instanceof Error
            ? err.message
            : "Erreur requête Jarvis.";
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
          ? "Briefing généré avec l'IA."
          : "Briefing généré en mode local.",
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
        res.llm_used ? "Synthèse IA prête." : "Synthèse locale appliquée.",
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
      const label =
        res.new_status === "acknowledged"
          ? "acquittée"
          : res.new_status === "dismissed"
            ? "écartée"
            : "réactivée";
      pushToast(`Menace ${label}.`, "info");
      queryClient.invalidateQueries({ queryKey: ["jarvis-overview"] });
      queryClient.invalidateQueries({ queryKey: ["jarvis-overview-rail"] });
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  // Merge canonical 8 zones (3 concentric rings) with API metrics
  const zones = useMemo<
    Array<JarvisZoneSummary & { short_label: string; full_label: string; hint: string; ring: 1 | 2 | 3 }>
  >(() => {
    const apiMap = new Map<string, JarvisZoneSummary>();
    for (const z of overview?.zones ?? []) {
      apiMap.set(z.zone_id, z);
    }
    return CANONICAL_ZONES.map((cz) => {
      const hit = apiMap.get(cz.zone_id);
      return {
        zone_id: cz.zone_id,
        zone_label: hit?.zone_label || cz.full_label,
        short_label: cz.short_label,
        full_label: cz.full_label,
        hint: cz.hint,
        ring: cz.ring,
        ring_label: hit?.ring_label ?? RING_BADGE_META[cz.ring].label,
        concordances_count: hit?.concordances_count ?? 0,
        critical_count: hit?.critical_count ?? 0,
        high_count: hit?.high_count ?? 0,
        max_score: hit?.max_score ?? 0,
        active_fluxes: hit?.active_fluxes ?? [],
        latest_seen_at: hit?.latest_seen_at ?? null,
      };
    });
  }, [overview?.zones]);

  // Filtered and sorted concordances (score décroissant, puis Cercle 1 Djibouti prioritaire)
  const concordances = useMemo<JarvisConcordance[]>(() => {
    const raw = overview?.concordances ?? [];
    return raw
      .filter((c) => {
        const cRing = c.ring ?? ZONE_RING_BY_ID.get(c.zone_id) ?? 3;
        if (ringFilter !== "all" && String(cRing) !== ringFilter) return false;
        if (selectedZone !== "all" && c.zone_id !== selectedZone) return false;
        if (statusFilter !== "all" && c.status !== statusFilter) return false;
        if (c.threat_score < minScoreFilter) return false;
        return true;
      })
      .slice()
      .sort((a, b) => {
        if (b.threat_score !== a.threat_score) return b.threat_score - a.threat_score;
        const ra = a.ring ?? ZONE_RING_BY_ID.get(a.zone_id) ?? 3;
        const rb = b.ring ?? ZONE_RING_BY_ID.get(b.zone_id) ?? 3;
        if (ra !== rb) return ra - rb;
        return (b.last_seen_at || "").localeCompare(a.last_seen_at || "");
      });
  }, [overview?.concordances, ringFilter, selectedZone, statusFilter, minScoreFilter]);

  // Keep a valid item selected for Master–Detail
  useEffect(() => {
    if (concordances.length === 0) {
      setSelectedConcordanceKey(null);
      return;
    }
    if (!selectedConcordanceKey || !concordances.some((c) => c.concordance_key === selectedConcordanceKey)) {
      setSelectedConcordanceKey(concordances[0].concordance_key);
    }
  }, [concordances, selectedConcordanceKey]);

  const selectedConcordance = useMemo(
    () => concordances.find((c) => c.concordance_key === selectedConcordanceKey) ?? concordances[0] ?? null,
    [concordances, selectedConcordanceKey]
  );

  const activeTotalCount = useMemo(
    () => (overview?.concordances ?? []).filter((c) => c.status === "active").length,
    [overview?.concordances]
  );

  const criticalActiveCount = useMemo(
    () =>
      (overview?.concordances ?? []).filter(
        (c) => c.status === "active" && (c.severity === "critical" || c.threat_score >= 75)
      ).length,
    [overview?.concordances]
  );

  const activeBriefing =
    briefingsBySlot[briefingSlot] ?? overview?.latest_briefings?.[briefingSlot] ?? null;

  const monthlyBudget = budget?.monthly_budget_usd ?? settingsForm.monthly_budget_usd ?? 3.0;
  const monthlySpent = budget?.monthly_spent_usd ?? 0;
  const monthlyPct = Math.min(
    100,
    Math.max(
      0,
      budget?.monthly_pct ?? (monthlyBudget > 0 ? (monthlySpent / monthlyBudget) * 100 : 0)
    )
  );

  const budgetDotColor = budget?.circuit_breaker_open
    ? "bg-[#cd4246]"
    : budget?.sovereign_strict_mode || monthlyPct >= 80
      ? "bg-[#ec9a3c]"
      : budget?.provider === "disabled"
        ? "bg-slate-500"
        : "bg-[#32a467]";

  const handleSubmitQuery = (e: React.FormEvent) => {
    e.preventDefault();
    const q = question.trim();
    if (!q) return;
    queryMut.mutate({ q });
  };

  const tabs: Array<{ id: JarvisTabId; label: string }> = [
    { id: "threats", label: "Menaces" },
    { id: "copilot", label: "Copilote" },
    { id: "briefings", label: "Briefings" },
  ];

  const handleTabKeyDown = (e: React.KeyboardEvent, idx: number) => {
    let nextIdx: number | null = null;
    if (e.key === "ArrowRight") nextIdx = (idx + 1) % tabs.length;
    else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + tabs.length) % tabs.length;
    else if (e.key === "Home") nextIdx = 0;
    else if (e.key === "End") nextIdx = tabs.length - 1;

    if (nextIdx !== null) {
      e.preventDefault();
      setActiveTab(tabs[nextIdx].id);
      tabRefs.current[nextIdx]?.focus();
    }
  };

  // Selected concordance derived fields
  const selectedOverride = selectedConcordance
    ? analysisOverrides[selectedConcordance.concordance_key]
    : undefined;
  const selectedAi = selectedConcordance
    ? selectedOverride?.analysis ?? selectedConcordance.ai_analysis ?? null
    : null;
  const selectedSources = selectedConcordance
    ? selectedOverride?.verified_sources ?? selectedConcordance.verified_sources
    : undefined;
  const isAnalyzingSelected = Boolean(
    selectedConcordance &&
      analyzingKey === selectedConcordance.concordance_key &&
      analyzeMut.isPending
  );

  return (
    <main className="flex-1 flex flex-col min-h-0 overflow-hidden bg-[#111418] text-[#dce0e5]">
      {/* 1. BARRE SUPÉRIEURE COMPACTE UNIQUE (~50px) */}
      <header className="shrink-0 h-[50px] border-b border-[#252a31] bg-[#161a20] px-4 flex items-center justify-between gap-4">
        <div className="flex items-center gap-6 min-w-0 h-full">
          <div className="flex items-center gap-2 shrink-0">
            <Bot className="h-4 w-4 text-[#4c90f0]" aria-hidden="true" />
            <h1 className="text-sm font-semibold tracking-tight text-[#f6f7f9]">Jarvis</h1>
          </div>

          <div
            role="tablist"
            aria-label="Espaces Jarvis"
            className="flex items-center gap-1 h-full"
          >
            {tabs.map((tab, idx) => {
              const selected = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  ref={(el) => {
                    tabRefs.current[idx] = el;
                  }}
                  id={`${tabIdPrefix}-tab-${tab.id}`}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  tabIndex={selected ? 0 : -1}
                  onClick={() => setActiveTab(tab.id)}
                  onKeyDown={(e) => handleTabKeyDown(e, idx)}
                  className={`relative h-full px-3 inline-flex items-center gap-2 text-xs font-medium transition-colors cursor-pointer whitespace-nowrap ${
                    selected
                      ? "text-[#f6f7f9] after:content-[''] after:absolute after:inset-x-0 after:bottom-0 after:border-b-2 after:border-[#4c90f0]"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  <span>{tab.label}</span>
                  {tab.id === "threats" && activeTotalCount > 0 && (
                    <span
                      className={`inline-flex items-center gap-1 rounded-[3px] px-1.5 py-0.2 ov-mono text-[10px] ${
                        criticalActiveCount > 0
                          ? "bg-rose-950/70 text-rose-300"
                          : "bg-[#252a31] text-slate-300"
                      }`}
                    >
                      {activeTotalCount}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {/* Fenêtre temporelle */}
          <div
            role="group"
            aria-label="Fenêtre temporelle"
            className="hidden sm:inline-flex rounded-[4px] border border-[#2a3038] bg-[#111418] p-0.5 ov-tabular"
          >
            {WINDOW_OPTIONS.map((opt) => {
              const active = hours === opt;
              return (
                <button
                  key={opt}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setHours(opt)}
                  className={`rounded-[3px] px-2 py-0.5 text-[11px] font-medium transition-colors cursor-pointer ${
                    active ? "bg-[#252a31] text-white" : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  {opt}h
                </button>
              );
            })}
          </div>

          {/* Pastille budget discrète (ouvre les réglages & détails) */}
          <button
            type="button"
            onClick={() => setSettingsOpen(true)}
            title="Voir le budget IA et les réglages Jarvis"
            className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#2a3038] bg-[#111418] px-2.5 py-1 ov-mono text-[11px] text-slate-200 hover:border-[#404854] hover:text-white transition-colors cursor-pointer"
          >
            <span className={`h-1.5 w-1.5 rounded-full ${budgetDotColor}`} aria-hidden="true" />
            <span>
              ${monthlySpent.toFixed(2)} / ${monthlyBudget.toFixed(2)}
            </span>
          </button>

          {/* Action principale unique */}
          <button
            type="button"
            disabled={correlateMut.isPending}
            onClick={() => correlateMut.mutate()}
            className="inline-flex items-center gap-1.5 rounded-[4px] bg-[#2d72d2] px-3 py-1 text-xs font-medium text-white hover:bg-[#215db0] disabled:opacity-50 transition-colors cursor-pointer"
          >
            {correlateMut.isPending ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <Zap className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            <span>Corréler</span>
          </button>

          {/* Icône réglages */}
          <button
            type="button"
            onClick={() => setSettingsOpen(true)}
            aria-label="Réglages Jarvis"
            title="Réglages Jarvis"
            className="inline-flex h-7 w-7 items-center justify-center rounded-[4px] text-slate-400 hover:bg-[#252a31] hover:text-white transition-colors cursor-pointer"
          >
            <Settings2 className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>
      </header>

      {/* 2. ONGLET MENACES — MAÎTRE / DÉTAIL ÉPURÉ */}
      {activeTab === "threats" && (
        <section
          role="tabpanel"
          aria-labelledby={`${tabIdPrefix}-tab-threats`}
          className="flex-1 flex flex-col min-h-0 overflow-hidden"
        >
          {/* Bandeau filtres 1 ligne */}
          <div className="shrink-0 border-b border-[#252a31] bg-[#111418] px-4 py-2 flex items-center justify-between gap-3">
            <div
              role="group"
              aria-label="Corridors Djibouti"
              className="ov-scroll-fade-x flex items-center gap-1.5 overflow-x-auto min-w-0 py-0.5"
            >
              <button
                type="button"
                aria-pressed={selectedZone === "all" && ringFilter === "all"}
                onClick={() => {
                  setSelectedZone("all");
                  setRingFilter("all");
                }}
                className={`shrink-0 rounded-[4px] px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer ${
                  selectedZone === "all" && ringFilter === "all"
                    ? "bg-[#252a31] text-white"
                    : "text-slate-400 hover:bg-[#1c2127] hover:text-slate-200"
                }`}
              >
                Toutes
              </button>

              {zones.map((z, idx) => {
                const prevRing = idx > 0 ? zones[idx - 1].ring : z.ring;
                const showDivider = idx > 0 && prevRing !== z.ring;
                const active = selectedZone === z.zone_id;
                const dotClass =
                  z.critical_count > 0
                    ? "bg-[#cd4246]"
                    : z.max_score >= 55
                      ? "bg-[#ec9a3c]"
                      : null;
                return (
                  <Fragment key={z.zone_id}>
                    {showDivider && (
                      <span
                        aria-hidden="true"
                        className="h-3.5 w-px bg-[#2a3038] mx-0.5 shrink-0"
                      />
                    )}
                    <button
                      type="button"
                      aria-pressed={active}
                      title={`${z.full_label} — ${z.hint}`}
                      onClick={() => {
                        setRingFilter("all");
                        setSelectedZone(active ? "all" : z.zone_id);
                      }}
                      className={`shrink-0 inline-flex items-center gap-1.5 rounded-[4px] px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer ${
                        active
                          ? "bg-[#162436] text-[#8abbff] ring-1 ring-inset ring-[#4c90f0]/50"
                          : z.ring === 1
                            ? "text-slate-200 hover:bg-[#1c2127] hover:text-white"
                            : "text-slate-400 hover:bg-[#1c2127] hover:text-slate-200"
                      }`}
                    >
                      {dotClass && (
                        <span className={`h-1.5 w-1.5 rounded-full ${dotClass}`} aria-hidden="true" />
                      )}
                      <span>{z.short_label}</span>
                      {z.concordances_count > 0 && (
                        <span className="ov-mono text-[10px] text-slate-500">
                          {z.concordances_count}
                        </span>
                      )}
                    </button>
                  </Fragment>
                );
              })}
            </div>

            {/* Sélecteurs discrets : Périmètre (3 cercles), Statut, Score */}
            <div className="flex items-center gap-2 shrink-0">
              <select
                aria-label="Filtrer par cercle Djibouti"
                value={ringFilter}
                onChange={(e) => {
                  setSelectedZone("all");
                  setRingFilter(e.target.value as "all" | "1" | "2" | "3");
                }}
                className="rounded-[4px] border border-[#2a3038] bg-[#161a20] px-2 py-1 text-xs text-slate-200 cursor-pointer"
              >
                <option value="all">3 cercles</option>
                <option value="1">Djibouti seul</option>
                <option value="2">Frontières</option>
                <option value="3">Périphérie</option>
              </select>

              <select
                aria-label="Filtrer par statut"
                value={statusFilter}
                onChange={(e) =>
                  setStatusFilter(
                    e.target.value as "active" | "all" | "acknowledged" | "dismissed"
                  )
                }
                className="rounded-[4px] border border-[#2a3038] bg-[#161a20] px-2 py-1 text-xs text-slate-200 cursor-pointer"
              >
                <option value="active">Actives</option>
                <option value="acknowledged">Acquittées</option>
                <option value="dismissed">Écartées</option>
                <option value="all">Tous statuts</option>
              </select>

              <select
                aria-label="Filtrer par score"
                value={minScoreFilter}
                onChange={(e) => setMinScoreFilter(Number(e.target.value))}
                className="rounded-[4px] border border-[#2a3038] bg-[#161a20] px-2 py-1 text-xs text-slate-200 cursor-pointer ov-tabular"
              >
                <option value={0}>Tous scores</option>
                <option value={55}>Score ≥ 55</option>
                <option value={75}>Critiques ≥ 75</option>
              </select>
            </div>
          </div>

          {/* Zone Maître–Détail 2 colonnes */}
          <div className="flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-12 overflow-hidden">
            {/* COLONNE GAUCHE : LISTE SCANNABLE */}
            <aside
              aria-label="Liste des menaces corrélées"
              className="lg:col-span-5 xl:col-span-4 border-b lg:border-b-0 lg:border-r border-[#252a31] bg-[#13171d] overflow-y-auto min-h-0"
            >
              {overviewQuery.isLoading ? (
                <div className="p-4 space-y-3" aria-busy="true">
                  <div className="h-16 animate-pulse rounded-[4px] bg-[#1c2127]" />
                  <div className="h-16 animate-pulse rounded-[4px] bg-[#1c2127]" />
                  <div className="h-16 animate-pulse rounded-[4px] bg-[#1c2127]" />
                </div>
              ) : concordances.length === 0 ? (
                <div className="flex flex-col items-center justify-center text-center px-6 py-16 space-y-3">
                  <Radio className="h-5 w-5 text-slate-500" aria-hidden="true" />
                  <p className="text-xs text-slate-400">
                    Aucune menace pour ce filtre.
                  </p>
                  <button
                    type="button"
                    onClick={() => correlateMut.mutate()}
                    className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#2f343c] bg-[#1c2127] px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-[#4c90f0] cursor-pointer"
                  >
                    <Zap className="h-3.5 w-3.5 text-[#4c90f0]" aria-hidden="true" />
                    <span>Corréler</span>
                  </button>
                </div>
              ) : (
                <div className="divide-y divide-[#1e232a]">
                  {concordances.map((conc) => {
                    const sev = getSeverityMeta(conc.severity, conc.threat_score);
                    const isSelected = selectedConcordance?.concordance_key === conc.concordance_key;
                    const hasAi = Boolean(
                      analysisOverrides[conc.concordance_key]?.analysis ?? conc.ai_analysis
                    );
                    const zoneShort = ZONE_SHORT_BY_ID.get(conc.zone_id) || conc.zone_label;
                    const cRing = conc.ring ?? ZONE_RING_BY_ID.get(conc.zone_id) ?? 3;
                    const sourcesCount =
                      conc.verified_sources?.length || conc.source_refs?.length || 0;

                    return (
                      <button
                        key={conc.concordance_key}
                        type="button"
                        aria-current={isSelected ? "true" : undefined}
                        onClick={() => setSelectedConcordanceKey(conc.concordance_key)}
                        className={`w-full text-left px-4 py-3.5 border-l-2 transition-colors cursor-pointer ${
                          isSelected
                            ? "border-l-[#4c90f0] bg-[#1b222c]"
                            : "border-l-transparent hover:bg-[#181d24]"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2 text-[11px]">
                          <div className="flex items-center gap-2 min-w-0">
                            <span
                              className={`h-2 w-2 rounded-full shrink-0 ${sev.dot}`}
                              aria-hidden="true"
                            />
                            <span className={`ov-mono font-semibold ${sev.scoreText}`}>
                              {conc.threat_score}
                            </span>
                            <span
                              className={`truncate ${
                                cRing === 1 ? "text-[#8abbff] font-medium" : "text-slate-400"
                              }`}
                            >
                              {zoneShort}
                            </span>
                            {hasAi && (
                              <Sparkles
                                className="h-3 w-3 text-[#4c90f0] shrink-0"
                                aria-label="Analysée par IA"
                              />
                            )}
                          </div>
                          <span className="ov-mono text-[10px] text-slate-500 shrink-0">
                            {formatRelativeTime(conc.last_seen_at)}
                          </span>
                        </div>

                        <div className="mt-1.5 text-[13px] font-medium text-[#f6f7f9] leading-snug line-clamp-2">
                          {conc.title}
                        </div>

                        <div className="mt-1.5 flex items-center justify-between text-[11px] text-slate-500">
                          <span>
                            {conc.flux_types.length} flux · {sourcesCount} source
                            {sourcesCount > 1 ? "s" : ""}
                          </span>
                          {conc.status !== "active" && (
                            <span className="text-slate-400">
                              {conc.status === "acknowledged" ? "Acquittée" : "Écartée"}
                            </span>
                          )}
                        </div>
                      </button>
                    );
                  })}
                </div>
              )}
            </aside>

            {/* COLONNE DROITE : INSPECTEUR DÉDIÉ */}
            <div className="lg:col-span-7 xl:col-span-8 overflow-y-auto min-h-0 bg-[#111418]">
              {selectedConcordance ? (
                (() => {
                  const sev = getSeverityMeta(
                    selectedConcordance.severity,
                    selectedConcordance.threat_score
                  );
                  const zoneFull =
                    ZONE_FULL_BY_ID.get(selectedConcordance.zone_id) ||
                    selectedConcordance.zone_label;
                  const selectedRing =
                    selectedConcordance.ring ??
                    ZONE_RING_BY_ID.get(selectedConcordance.zone_id) ??
                    3;
                  const ringBadge = RING_BADGE_META[selectedRing] ?? RING_BADGE_META[3];

                  return (
                    <article className="max-w-3xl px-6 py-6 space-y-6">
                      {/* En-tête menace */}
                      <div className="space-y-3 border-b border-[#20252d] pb-5">
                        <div className="flex flex-wrap items-center gap-2 text-xs">
                          <span
                            className={`rounded-[3px] border px-2 py-0.5 ov-mono text-[11px] font-semibold ${sev.badge}`}
                          >
                            {sev.label} · {selectedConcordance.threat_score}
                          </span>
                          <span
                            className={`rounded-[3px] border px-1.5 py-0.5 text-[11px] font-medium ${ringBadge.className}`}
                          >
                            {ringBadge.label}
                          </span>
                          <span className="text-slate-300 font-medium">{zoneFull}</span>
                          <span className="text-slate-500">·</span>
                          <span className="ov-mono text-[11px] text-slate-400">
                            {formatRelativeTime(selectedConcordance.last_seen_at)}
                          </span>
                        </div>

                        <h2 className="text-lg font-semibold text-[#f6f7f9] leading-snug">
                          {selectedConcordance.title}
                        </h2>

                        {/* Actions propres : 1 bouton primaire + actions discrètes */}
                        <div className="flex flex-wrap items-center gap-2 pt-1">
                          <button
                            type="button"
                            disabled={isAnalyzingSelected}
                            onClick={() =>
                              analyzeMut.mutate({
                                key: selectedConcordance.concordance_key,
                                forceRefresh: Boolean(selectedAi),
                              })
                            }
                            className="inline-flex items-center gap-1.5 rounded-[4px] bg-[#2d72d2] px-3 py-1.5 text-xs font-medium text-white hover:bg-[#215db0] disabled:opacity-50 transition-colors cursor-pointer"
                          >
                            {isAnalyzingSelected ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                            ) : (
                              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                            )}
                            <span>{selectedAi ? "Actualiser IA" : "Analyser IA"}</span>
                          </button>

                          {selectedConcordance.status !== "acknowledged" && (
                            <button
                              type="button"
                              disabled={statusMut.isPending}
                              onClick={() =>
                                statusMut.mutate({
                                  key: selectedConcordance.concordance_key,
                                  status: "acknowledged",
                                })
                              }
                              className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#2a3038] bg-[#161a20] px-2.5 py-1.5 text-xs text-slate-300 hover:border-emerald-600/50 hover:text-emerald-300 transition-colors cursor-pointer"
                            >
                              <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Acquitter</span>
                            </button>
                          )}

                          {selectedConcordance.status !== "dismissed" ? (
                            <button
                              type="button"
                              disabled={statusMut.isPending}
                              onClick={() =>
                                statusMut.mutate({
                                  key: selectedConcordance.concordance_key,
                                  status: "dismissed",
                                })
                              }
                              className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#2a3038] bg-[#161a20] px-2.5 py-1.5 text-xs text-slate-400 hover:border-rose-600/50 hover:text-rose-300 transition-colors cursor-pointer"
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
                                  key: selectedConcordance.concordance_key,
                                  status: "active",
                                })
                              }
                              className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#2a3038] bg-[#161a20] px-2.5 py-1.5 text-xs text-slate-300 hover:border-[#4c90f0] transition-colors cursor-pointer"
                            >
                              <span>Réactiver</span>
                            </button>
                          )}
                        </div>
                      </div>

                      {/* Corps principal : Synthèse IA si disponible, sinon résumé initial */}
                      {selectedAi ? (
                        <div className="space-y-5">
                          <div className="flex items-center justify-between gap-2">
                            <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                              Synthèse Jarvis
                            </h3>
                            <ProvenanceTag
                              llmUsed={
                                selectedOverride
                                  ? selectedOverride.llm_used
                                  : selectedConcordance.llm_analyzed
                              }
                              cached={selectedOverride?.cached}
                              model={selectedOverride?.model}
                              fallbackReason={selectedOverride?.fallback_reason}
                            />
                          </div>

                          {selectedOverride && selectedOverride.stripped_citations_count > 0 && (
                            <div className="flex items-center gap-2 rounded-[4px] border border-amber-600/40 bg-amber-950/30 px-3 py-2 text-xs text-amber-200">
                              <AlertTriangle
                                className="h-3.5 w-3.5 text-amber-400 shrink-0"
                                aria-hidden="true"
                              />
                              <span>
                                {selectedOverride.stripped_citations_count} citation(s) non vérifiée(s)
                                écartée(s).
                              </span>
                            </div>
                          )}

                          <div className="space-y-4 text-[13.5px] leading-relaxed text-slate-200">
                            <div>
                              <div className="text-[11px] font-semibold text-rose-300 mb-1">
                                Évaluation
                              </div>
                              <p>
                                <JarvisCitedText
                                  text={selectedAi.threat_assessment}
                                  onNavigate={handleNavigateRef}
                                />
                              </p>
                            </div>

                            <div>
                              <div className="text-[11px] font-semibold text-amber-300 mb-1">
                                Impact corridor
                              </div>
                              <p>
                                <JarvisCitedText
                                  text={selectedAi.zone_impact}
                                  onNavigate={handleNavigateRef}
                                />
                              </p>
                            </div>

                            <div>
                              <div className="text-[11px] font-semibold text-[#8abbff] mb-1">
                                Recoupement multi-flux
                              </div>
                              <p>
                                <JarvisCitedText
                                  text={selectedAi.cross_flux_synthesis}
                                  onNavigate={handleNavigateRef}
                                />
                              </p>
                            </div>
                          </div>

                          {selectedAi.recommended_actions &&
                            selectedAi.recommended_actions.length > 0 && (
                              <div className="rounded-[4px] border border-[#252a31] bg-[#161a20] p-4 space-y-2">
                                <div className="text-[11px] font-semibold uppercase tracking-wider text-emerald-300">
                                  Actions recommandées
                                </div>
                                <ul className="space-y-1.5 text-[13px] text-slate-200">
                                  {selectedAi.recommended_actions.map((act, idx) => (
                                    <li key={idx} className="flex items-start gap-2">
                                      <ChevronRight
                                        className="h-3.5 w-3.5 text-emerald-400 shrink-0 mt-1"
                                        aria-hidden="true"
                                      />
                                      <span>
                                        <JarvisCitedText
                                          text={act}
                                          onNavigate={handleNavigateRef}
                                        />
                                      </span>
                                    </li>
                                  ))}
                                </ul>
                              </div>
                            )}

                          {/* Résumé initial replié pour éviter la redondance visuelle */}
                          <details className="rounded-[4px] border border-[#20252d] bg-[#14181e] px-3.5 py-2.5 text-xs text-slate-300">
                            <summary className="cursor-pointer font-medium text-slate-400 hover:text-slate-200 select-none">
                              Résumé automatique initial
                            </summary>
                            <p className="mt-2 leading-relaxed text-slate-300">
                              <JarvisCitedText
                                text={selectedConcordance.summary_deterministic}
                                onNavigate={handleNavigateRef}
                              />
                            </p>
                          </details>
                        </div>
                      ) : (
                        <div className="space-y-3">
                          <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                            Résumé de concordance
                          </h3>
                          <p className="text-[13.5px] leading-relaxed text-slate-200">
                            <JarvisCitedText
                              text={selectedConcordance.summary_deterministic}
                              onNavigate={handleNavigateRef}
                            />
                          </p>
                          <p className="text-xs text-slate-500">
                            Cliquez sur « Analyser IA » pour l'évaluation complète et les actions recommandées.
                          </p>
                        </div>
                      )}

                      {/* Sources vérifiées cliquables */}
                      <VerifiedSourcesList
                        verifiedSources={selectedSources}
                        rawRefs={selectedConcordance.source_refs}
                        onNavigate={handleNavigateRef}
                      />

                      {/* Métadonnées techniques repliées (Modern Web Guidance : disclosure à la demande) */}
                      <details className="rounded-[4px] border border-[#20252d] bg-[#14181e] px-3.5 py-2.5 text-xs">
                        <summary className="cursor-pointer font-medium text-slate-400 hover:text-slate-200 select-none">
                          Détails techniques (flux, entités, référence)
                        </summary>
                        <div className="mt-3 space-y-2.5 text-slate-300">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="text-slate-500 mr-1">Flux :</span>
                            {selectedConcordance.flux_types.map((fx) => (
                              <span
                                key={fx}
                                className="rounded-[3px] border border-[#2f343c] bg-[#111418] px-2 py-0.5 text-[11px]"
                              >
                                {FLUX_LABELS[fx] ?? fx}
                              </span>
                            ))}
                          </div>
                          {selectedConcordance.entities.length > 0 && (
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="text-slate-500 mr-1">Entités :</span>
                              {selectedConcordance.entities.map((ent) => (
                                <span
                                  key={ent}
                                  className="rounded-[3px] border border-[#2f343c] bg-[#111418] px-2 py-0.5 text-[11px]"
                                >
                                  {ent}
                                </span>
                              ))}
                            </div>
                          )}
                          <div className="flex flex-wrap items-center gap-4 text-[11px] text-slate-400 ov-mono pt-1">
                            <span>Type : {selectedConcordance.threat_type}</span>
                            <span>ID : {selectedConcordance.concordance_key}</span>
                          </div>
                        </div>
                      </details>
                    </article>
                  );
                })()
              ) : (
                <div className="h-full flex flex-col items-center justify-center text-center p-8 text-slate-500 space-y-2">
                  <Bot className="h-6 w-6 text-slate-600" aria-hidden="true" />
                  <p className="text-xs">Sélectionnez une menace pour afficher son analyse.</p>
                </div>
              )}
            </div>
          </div>
        </section>
      )}

      {/* 3. ONGLET COPILOTE — RECHERCHE & ANALYSE CALME */}
      {activeTab === "copilot" && (
        <section
          role="tabpanel"
          aria-labelledby={`${tabIdPrefix}-tab-copilot`}
          className="flex-1 overflow-y-auto px-6 py-8"
        >
          <div className="max-w-3xl mx-auto space-y-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <MessageSquare className="h-4 w-4 text-[#4c90f0]" aria-hidden="true" />
                <h2 className="text-sm font-semibold text-[#f6f7f9]">Copilote Jarvis</h2>
              </div>

              <select
                aria-label="Zone ciblée pour le copilote"
                value={selectedZone}
                onChange={(e) => setSelectedZone(e.target.value)}
                className="rounded-[4px] border border-[#2a3038] bg-[#161a20] px-2.5 py-1 text-xs text-slate-200 cursor-pointer"
              >
                <option value="all">Toutes les zones ({hours}h)</option>
                {CANONICAL_ZONES.map((z) => (
                  <option key={z.zone_id} value={z.zone_id}>
                    {z.full_label} ({hours}h)
                  </option>
                ))}
              </select>
            </div>

            <form
              onSubmit={handleSubmitQuery}
              className="flex items-center gap-2 rounded-md border border-[#2f343c] bg-[#161a20] p-1.5 focus-within:border-[#4c90f0] transition-colors"
            >
              <label htmlFor="jarvis-copilot-input" className="sr-only">
                Question opérationnelle pour Jarvis
              </label>
              <input
                id="jarvis-copilot-input"
                type="text"
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="Interroger Jarvis sur Djibouti, les frontières, la Mer Rouge ou le cyber .dj..."
                className="flex-1 bg-transparent px-3 py-2 text-sm text-[#f6f7f9] placeholder:text-slate-500 focus:outline-none"
              />
              <button
                type="submit"
                disabled={queryMut.isPending || !question.trim()}
                className="inline-flex items-center gap-1.5 rounded-[4px] bg-[#2d72d2] px-3.5 py-2 text-xs font-medium text-white hover:bg-[#215db0] disabled:opacity-50 transition-colors cursor-pointer shrink-0"
              >
                {queryMut.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                ) : (
                  <Send className="h-3.5 w-3.5" aria-hidden="true" />
                )}
                <span>Interroger</span>
              </button>
            </form>

            {/* Suggestions affichées uniquement tant qu'aucune réponse n'occupe l'écran */}
            {!queryResult && (
              <div className="flex flex-wrap gap-2">
                {QUICK_PROMPTS.map((qp) => (
                  <button
                    key={qp.label}
                    type="button"
                    disabled={queryMut.isPending}
                    onClick={() => {
                      setQuestion(qp.question);
                      queryMut.mutate({ q: qp.question, zoneId: qp.zoneId ?? null });
                    }}
                    className="rounded-[4px] border border-[#252a31] bg-[#161a20] px-3 py-1.5 text-xs text-slate-300 hover:border-[#4c90f0] hover:text-white transition-colors cursor-pointer"
                  >
                    {qp.label}
                  </button>
                ))}
              </div>
            )}

            {queryError && (
              <div
                role="alert"
                className="rounded-[4px] border border-rose-600/50 bg-rose-950/35 px-4 py-3 text-xs text-rose-200"
              >
                {queryError}
              </div>
            )}

            {queryResult && (
              <div className="rounded-md border border-[#252a31] bg-[#161a20] p-6 space-y-5">
                <div className="flex items-center justify-between gap-2 border-b border-[#20252d] pb-3">
                  <ProvenanceTag
                    llmUsed={queryResult.llm_used}
                    cached={queryResult.cached}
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
                    title="Forcer une nouvelle analyse"
                    className="inline-flex items-center gap-1 rounded-[4px] px-2 py-1 text-[11px] text-slate-400 hover:bg-[#252a31] hover:text-white transition-colors cursor-pointer"
                  >
                    <RefreshCw className="h-3 w-3" aria-hidden="true" />
                    <span>Actualiser</span>
                  </button>
                </div>

                {queryResult.stripped_citations_count > 0 && (
                  <div className="flex items-center gap-2 rounded-[4px] border border-amber-600/40 bg-amber-950/30 px-3 py-2 text-xs text-amber-200">
                    <AlertTriangle
                      className="h-3.5 w-3.5 text-amber-400 shrink-0"
                      aria-hidden="true"
                    />
                    <span>
                      {queryResult.stripped_citations_count} citation(s) non vérifiée(s) écartée(s).
                    </span>
                  </div>
                )}

                <p className="text-[14px] leading-relaxed text-slate-100 whitespace-pre-line">
                  <JarvisCitedText text={queryResult.answer} onNavigate={handleNavigateRef} />
                </p>

                {queryResult.key_findings && queryResult.key_findings.length > 0 && (
                  <ul className="space-y-2 border-t border-[#20252d] pt-4">
                    {queryResult.key_findings.map((kf, idx) => (
                      <li
                        key={idx}
                        className="text-[13px] leading-relaxed text-slate-200 flex items-start gap-2"
                      >
                        <ChevronRight
                          className="h-3.5 w-3.5 text-[#4c90f0] shrink-0 mt-1"
                          aria-hidden="true"
                        />
                        <span>
                          <JarvisCitedText text={kf} onNavigate={handleNavigateRef} />
                        </span>
                      </li>
                    ))}
                  </ul>
                )}

                {queryResult.confidence_note && (
                  <p className="text-xs text-slate-400">{queryResult.confidence_note}</p>
                )}

                <VerifiedSourcesList
                  verifiedSources={queryResult.verified_sources}
                  rawRefs={queryResult.cited_refs}
                  onNavigate={handleNavigateRef}
                />
              </div>
            )}
          </div>
        </section>
      )}

      {/* 4. ONGLET BRIEFINGS — LECTURE EXECUTIVE ÉPURÉE */}
      {activeTab === "briefings" && (
        <section
          role="tabpanel"
          aria-labelledby={`${tabIdPrefix}-tab-briefings`}
          className="flex-1 overflow-y-auto px-6 py-6"
        >
          <div className="max-w-3xl mx-auto space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div
                role="group"
                aria-label="Créneau de briefing"
                className="inline-flex rounded-[4px] border border-[#2a3038] bg-[#161a20] p-0.5"
              >
                {(
                  [
                    { id: "midday", label: "Mi-Journée (12h)" },
                    { id: "evening", label: "Soirée" },
                    { id: "manual", label: "Manuel" },
                  ] as const
                ).map((slot) => (
                  <button
                    key={slot.id}
                    type="button"
                    aria-pressed={briefingSlot === slot.id}
                    onClick={() => setBriefingSlot(slot.id)}
                    className={`rounded-[3px] px-3 py-1 text-xs font-medium transition-colors cursor-pointer ${
                      briefingSlot === slot.id
                        ? "bg-[#252a31] text-white"
                        : "text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    {slot.label}
                  </button>
                ))}
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={briefingMut.isPending}
                  onClick={() =>
                    briefingMut.mutate({ slot: briefingSlot, forceRefresh: false })
                  }
                  className="inline-flex items-center gap-1.5 rounded-[4px] bg-[#2d72d2] px-3 py-1.5 text-xs font-medium text-white hover:bg-[#215db0] disabled:opacity-50 transition-colors cursor-pointer"
                >
                  {briefingMut.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                  ) : (
                    <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                  )}
                  <span>Générer</span>
                </button>

                {activeBriefing && (
                  <button
                    type="button"
                    disabled={briefingMut.isPending}
                    onClick={() =>
                      briefingMut.mutate({ slot: briefingSlot, forceRefresh: true })
                    }
                    aria-label="Actualiser le briefing"
                    title="Actualiser ce briefing"
                    className="inline-flex h-8 w-8 items-center justify-center rounded-[4px] border border-[#2a3038] bg-[#161a20] text-slate-300 hover:border-[#4c90f0] hover:text-white disabled:opacity-50 cursor-pointer"
                  >
                    <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                )}
              </div>
            </div>

            {activeBriefing ? (
              <article className="rounded-md border border-[#252a31] bg-[#161a20] p-6 space-y-5">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#20252d] pb-3">
                  <ProvenanceTag
                    llmUsed={activeBriefing.llm_used}
                    cached={activeBriefing.cached}
                    model={activeBriefing.model}
                    fallbackReason={activeBriefing.fallback_reason}
                  />
                  <span className="ov-mono text-[11px] text-slate-400">
                    {activeBriefing.briefing_date_eat} · {activeBriefing.window_hours}h
                  </span>
                </div>

                {activeBriefing.stripped_citations_count > 0 && (
                  <div className="flex items-center gap-2 rounded-[4px] border border-amber-600/40 bg-amber-950/30 px-3 py-2 text-xs text-amber-200">
                    <AlertTriangle
                      className="h-3.5 w-3.5 text-amber-400 shrink-0"
                      aria-hidden="true"
                    />
                    <span>
                      {activeBriefing.stripped_citations_count} citation(s) non vérifiée(s) écartée(s).
                    </span>
                  </div>
                )}

                <h2 className="text-base font-semibold text-white leading-snug">
                  {activeBriefing.headline}
                </h2>

                <p className="text-[14px] leading-relaxed text-slate-200 whitespace-pre-line">
                  <JarvisCitedText
                    text={activeBriefing.executive_brief}
                    onNavigate={handleNavigateRef}
                  />
                </p>

                {activeBriefing.priority_zones && activeBriefing.priority_zones.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {activeBriefing.priority_zones.map((pz, idx) => (
                      <span
                        key={idx}
                        className="rounded-[3px] border border-rose-600/40 bg-rose-950/35 px-2 py-0.5 text-[11px] font-medium text-rose-200"
                      >
                        {pz}
                      </span>
                    ))}
                  </div>
                )}

                {activeBriefing.watchpoints_next_12h &&
                  activeBriefing.watchpoints_next_12h.length > 0 && (
                    <div className="border-t border-[#20252d] pt-4 space-y-2">
                      <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                        Points de vigilance 12h
                      </h3>
                      <ul className="space-y-1.5 text-[13px] text-slate-200">
                        {activeBriefing.watchpoints_next_12h.map((wp, idx) => (
                          <li key={idx} className="flex items-start gap-2">
                            <ChevronRight
                              className="h-3.5 w-3.5 text-[#4c90f0] shrink-0 mt-1"
                              aria-hidden="true"
                            />
                            <span>
                              <JarvisCitedText text={wp} onNavigate={handleNavigateRef} />
                            </span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                <VerifiedSourcesList
                  verifiedSources={activeBriefing.verified_sources}
                  rawRefs={activeBriefing.cited_refs}
                  onNavigate={handleNavigateRef}
                />
              </article>
            ) : (
              <div className="rounded-md border border-dashed border-[#2a3038] bg-[#161a20] px-6 py-14 text-center space-y-3">
                <FileText className="h-5 w-5 text-slate-500 mx-auto" aria-hidden="true" />
                <p className="text-xs text-slate-400">
                  Aucun briefing disponible pour ce créneau.
                </p>
                <button
                  type="button"
                  disabled={briefingMut.isPending}
                  onClick={() =>
                    briefingMut.mutate({ slot: briefingSlot, forceRefresh: false })
                  }
                  className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#2f343c] bg-[#1c2127] px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-[#4c90f0] cursor-pointer"
                >
                  <Sparkles className="h-3.5 w-3.5 text-[#4c90f0]" aria-hidden="true" />
                  <span>Générer le briefing</span>
                </button>
              </div>
            )}
          </div>
        </section>
      )}

      {/* 5. MODALE NATIVE <dialog> : BUDGET, TÉLÉMÉTRIE & RÉGLAGES (HORS ÉCRAN PRINCIPAL) */}
      <ModalDialog
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        title="Réglages & Budget Jarvis"
        subtitle="Suivi des plafonds IA et planification des briefings EAT."
        maxWidthClass="w-full max-w-xl"
        footer={
          <>
            <button
              type="button"
              onClick={() => setSettingsOpen(false)}
              className="rounded-[4px] border border-[#2f343c] bg-[#252a31] px-3 py-1.5 text-xs font-medium text-slate-200 hover:text-white cursor-pointer"
            >
              Fermer
            </button>
            <button
              type="submit"
              form="jarvis-settings-form"
              disabled={saveSettingsMut.isPending}
              className="rounded-[4px] bg-[#2d72d2] px-3.5 py-1.5 text-xs font-medium text-white hover:bg-[#215db0] disabled:opacity-50 cursor-pointer"
            >
              {saveSettingsMut.isPending ? "Enregistrement..." : "Enregistrer"}
            </button>
          </>
        }
      >
        <div className="space-y-5">
          {/* Télémétrie compacte déplacée dans la modale */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 text-xs">
            <div className="rounded-[4px] border border-[#2a3038] bg-[#111418] p-3 space-y-1">
              <div className="text-[10px] uppercase tracking-wider text-slate-400">Moteur</div>
              <div className="ov-mono font-semibold text-slate-100 truncate">
                {budget?.provider && budget.provider !== "disabled"
                  ? budget.model || budget.provider
                  : "Local (0 token)"}
              </div>
            </div>

            <div className="rounded-[4px] border border-[#2a3038] bg-[#111418] p-3 space-y-1.5">
              <div className="flex items-center justify-between text-[10px] uppercase tracking-wider text-slate-400">
                <span>Budget mois</span>
                <span className="ov-mono text-slate-200">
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
                  className={`h-full ${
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

            <div className="rounded-[4px] border border-[#2a3038] bg-[#111418] p-3 space-y-1">
              <div className="text-[10px] uppercase tracking-wider text-slate-400">
                Garde-fou ({budget?.daily_calls ?? 0}/{budget?.daily_max_calls ?? 20} j)
              </div>
              <div className="flex items-center gap-1.5 font-medium">
                {budget?.sovereign_strict_mode ? (
                  <>
                    <Lock className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                    <span className="text-amber-300">Souverain Strict</span>
                  </>
                ) : budget?.circuit_breaker_open ? (
                  <>
                    <ShieldAlert className="h-3.5 w-3.5 text-rose-400" aria-hidden="true" />
                    <span className="text-rose-300">Circuit ouvert</span>
                  </>
                ) : (
                  <>
                    <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                    <span className="text-emerald-300">Opérationnel</span>
                  </>
                )}
              </div>
            </div>
          </div>

          <form
            id="jarvis-settings-form"
            onSubmit={(e) => {
              e.preventDefault();
              saveSettingsMut.mutate(settingsForm);
            }}
            className="space-y-4 text-xs"
          >
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
              <label className="space-y-1">
                <span className="block text-[11px] text-slate-400">Budget mois ($)</span>
                <input
                  type="number"
                  step="0.1"
                  min="0.1"
                  value={settingsForm.monthly_budget_usd}
                  onChange={(e) =>
                    setSettingsForm((s) => ({
                      ...s,
                      monthly_budget_usd: Number(e.target.value),
                    }))
                  }
                  className="w-full rounded-[4px] border border-[#2f343c] bg-[#111418] px-2.5 py-1.5 ov-mono text-xs text-slate-100"
                />
              </label>

              <label className="space-y-1">
                <span className="block text-[11px] text-slate-400">Plafond jour ($)</span>
                <input
                  type="number"
                  step="0.01"
                  min="0.01"
                  value={settingsForm.daily_soft_cap_usd}
                  onChange={(e) =>
                    setSettingsForm((s) => ({
                      ...s,
                      daily_soft_cap_usd: Number(e.target.value),
                    }))
                  }
                  className="w-full rounded-[4px] border border-[#2f343c] bg-[#111418] px-2.5 py-1.5 ov-mono text-xs text-slate-100"
                />
              </label>

              <label className="space-y-1">
                <span className="block text-[11px] text-slate-400">Appels max / jour</span>
                <input
                  type="number"
                  min="1"
                  max="200"
                  value={settingsForm.daily_max_calls}
                  onChange={(e) =>
                    setSettingsForm((s) => ({
                      ...s,
                      daily_max_calls: Number(e.target.value),
                    }))
                  }
                  className="w-full rounded-[4px] border border-[#2f343c] bg-[#111418] px-2.5 py-1.5 ov-mono text-xs text-slate-100"
                />
              </label>

              <label className="space-y-1">
                <span className="block text-[11px] text-slate-400">Seuil auto-analyse</span>
                <input
                  type="number"
                  min="40"
                  max="100"
                  value={settingsForm.auto_trigger_threshold}
                  onChange={(e) =>
                    setSettingsForm((s) => ({
                      ...s,
                      auto_trigger_threshold: Number(e.target.value),
                    }))
                  }
                  className="w-full rounded-[4px] border border-[#2f343c] bg-[#111418] px-2.5 py-1.5 ov-mono text-xs text-slate-100"
                />
              </label>

              <label className="space-y-1">
                <span className="block text-[11px] text-slate-400">Cooldown (min)</span>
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
                  className="w-full rounded-[4px] border border-[#2f343c] bg-[#111418] px-2.5 py-1.5 ov-mono text-xs text-slate-100"
                />
              </label>

              <div className="grid grid-cols-2 gap-2">
                <label className="space-y-1">
                  <span className="block text-[11px] text-slate-400">Midi EAT</span>
                  <input
                    type="number"
                    min="0"
                    max="23"
                    value={settingsForm.midday_hour_eat}
                    onChange={(e) =>
                      setSettingsForm((s) => ({
                        ...s,
                        midday_hour_eat: Number(e.target.value),
                      }))
                    }
                    className="w-full rounded-[4px] border border-[#2f343c] bg-[#111418] px-2 py-1.5 ov-mono text-xs text-slate-100"
                  />
                </label>
                <label className="space-y-1">
                  <span className="block text-[11px] text-slate-400">Soir EAT</span>
                  <input
                    type="number"
                    min="0"
                    max="23"
                    value={settingsForm.evening_hour_eat}
                    onChange={(e) =>
                      setSettingsForm((s) => ({
                        ...s,
                        evening_hour_eat: Number(e.target.value),
                      }))
                    }
                    className="w-full rounded-[4px] border border-[#2f343c] bg-[#111418] px-2 py-1.5 ov-mono text-xs text-slate-100"
                  />
                </label>
              </div>
            </div>

            <div className="space-y-2 border-t border-[#252a31] pt-3 text-slate-200">
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={settingsForm.auto_analyze_critical}
                  onChange={(e) =>
                    setSettingsForm((s) => ({ ...s, auto_analyze_critical: e.target.checked }))
                  }
                  className="accent-[#4c90f0]"
                />
                <span>
                  Auto-analyse IA sur alertes critiques (score ≥ {settingsForm.auto_trigger_threshold})
                </span>
              </label>

              <label className="flex items-center gap-2 cursor-pointer">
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
                <span>Briefings proactifs ({settingsForm.midday_hour_eat}h et {settingsForm.evening_hour_eat}h EAT)</span>
              </label>
            </div>
          </form>
        </div>
      </ModalDialog>
    </main>
  );
}
