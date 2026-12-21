import { useState } from "react";
import {
  AlertTriangle,
  Bug,
  CheckCircle2,
  Compass,
  Copy,
  Download,
  ExternalLink,
  FileSearch,
  Film,
  GlobeLock,
  Lock,
  Plus,
  Printer,
  RefreshCw,
  Scale,
  ScanSearch,
  Search,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Terminal,
  Trash2,
  Upload,
  UserSearch,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import type {
  EnrichmentResponse,
  EvidenceVerifyResponse,
  ExifInspectionReport,
  PdfInspectionReport,
} from "../../types/api";
import { formatFullDate, formatRelativeTime, getCleanArticleUrl } from "../../utils/safe";
import { MediaVerifyPanel } from "./MediaVerifyPanel";
import { OsintPivotPanel, SanctionsOfflinePanel } from "./OsintPivotAndSanctionsPanel";
import { SocmintAvatarPanel } from "./SocmintAvatarPanel";
import { CorrelationSubPanel, SolarChronoPanel, ThreatFeedsSubPanel } from "./SolarAndFeedsExtras";
import { VideoArchiverPanel } from "./VideoArchiverPanel";

const IOC_TYPE_LABELS: Record<string, { label: string; color: string }> = {
  cve: { label: "CVE", color: "bg-rose-500/20 text-rose-200 border-rose-500/40" },
  ipv4: { label: "IPv4", color: "bg-amber-500/20 text-amber-200 border-amber-500/40" },
  domain: { label: "Domaine", color: "bg-orange-500/20 text-orange-200 border-orange-500/40" },
  sha256: { label: "SHA-256", color: "bg-violet-500/20 text-violet-200 border-violet-500/40" },
  sha1: { label: "SHA-1", color: "bg-purple-500/20 text-purple-200 border-purple-500/40" },
  md5: { label: "MD5", color: "bg-fuchsia-500/20 text-fuchsia-200 border-fuchsia-500/40" },
  crypto_btc: { label: "BTC", color: "bg-yellow-500/20 text-yellow-200 border-yellow-500/40" },
  crypto_eth: { label: "ETH", color: "bg-indigo-500/20 text-indigo-200 border-indigo-500/40" },
  crypto_tron: { label: "TRON/USDT", color: "bg-emerald-500/20 text-emerald-200 border-emerald-500/40" },
  email: { label: "Email", color: "bg-sky-500/20 text-sky-200 border-sky-500/40" },
  telegram_handle: { label: "Telegram", color: "bg-cyan-500/20 text-cyan-200 border-cyan-500/40" },
};

export function CyberCtiView() {
  const pushToast = useDeskStore((s) => s.pushToast);
  const analystRole = useDeskStore((s) => s.analystRole);
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const selectArticle = useDeskStore((s) => s.selectArticle);
  const setOpsecState = useDeskStore((s) => s.setOpsecState);
  const tab = useDeskStore((s) => s.activeCyberTab);
  const setTab = useDeskStore((s) => s.setActiveCyberTab);
  const qc = useQueryClient();

  // Filtres Radar CVE
  const [advSource, setAdvSource] = useState("all");
  const [advMatchedOnly, setAdvMatchedOnly] = useState(false);
  const [advKevOnly, setAdvKevOnly] = useState(false);
  const [advQuery, setAdvQuery] = useState("");
  const [stackName, setStackName] = useState("");
  const [stackVendor, setStackVendor] = useState("");
  const [stackCategory, setStackCategory] = useState("Réseau / VPN");
  const [stackKeywords, setStackKeywords] = useState("");

  // Filtres IOC
  const [iocType, setIocType] = useState("all");
  const [iocQuery, setIocQuery] = useState("");

  // Filtres Surface .dj
  const [surfaceStatus, setSurfaceStatus] = useState("open");
  const [brandName, setBrandName] = useState("");
  const [brandKw, setBrandKw] = useState("");
  const [brandDomains, setBrandDomains] = useState("");
  const [brandCategory, setBrandCategory] = useState("Institution");

  // Forensique fichier & vérifications scellés & enrichissement IOC
  const [fileReport, setFileReport] = useState<ExifInspectionReport | PdfInspectionReport | null>(null);
  const [verifyBySeal, setVerifyBySeal] = useState<Record<number, EvidenceVerifyResponse>>({});
  const [enrichedIoc, setEnrichedIoc] = useState<EnrichmentResponse | null>(null);

  // Queries
  const summaryQuery = useQuery({
    queryKey: ["cyber-summary"],
    queryFn: () => api.getCyberSummary(),
    refetchInterval: 60_000,
  });

  const advisoriesQuery = useQuery({
    queryKey: ["cyber-advisories", advSource, advMatchedOnly, advKevOnly, advQuery],
    queryFn: () =>
      api.getCyberAdvisories({
        source: advSource === "all" ? undefined : advSource,
        matched_only: advMatchedOnly || undefined,
        kev_only: advKevOnly || undefined,
        q: advQuery.trim() || undefined,
        limit: 120,
      }),
    enabled: tab === "radar",
  });

  const stackQuery = useQuery({
    queryKey: ["cyber-watch-stack"],
    queryFn: () => api.getCyberWatchStack(),
    enabled: tab === "radar",
  });

  const iocsQuery = useQuery({
    queryKey: ["cyber-iocs", iocType, iocQuery],
    queryFn: () =>
      api.getCyberIocs({
        ioc_type: iocType === "all" ? undefined : iocType,
        q: iocQuery.trim() || undefined,
        limit: 250,
      }),
    enabled: tab === "iocs",
  });

  const brandsQuery = useQuery({
    queryKey: ["cyber-brands"],
    queryFn: () => api.getCyberBrands(),
    enabled: tab === "surface",
  });

  const surfaceAlertsQuery = useQuery({
    queryKey: ["cyber-surface-alerts", surfaceStatus],
    queryFn: () =>
      api.getCyberSurfaceAlerts({
        status: surfaceStatus === "all" ? undefined : surfaceStatus,
        limit: 150,
      }),
    enabled: tab === "surface",
  });

  const evidenceQuery = useQuery({
    queryKey: ["evidence-seals"],
    queryFn: () => api.listEvidenceSeals(),
    enabled: tab === "evidence",
  });

  const opsecQuery = useQuery({
    queryKey: ["opsec-status"],
    queryFn: () => api.getOpsecStatus(),
    enabled: tab === "opsec",
  });

  const auditLogsQuery = useQuery({
    queryKey: ["audit-logs-cyber"],
    queryFn: () => api.getAuditLogs(40),
    enabled: tab === "opsec",
  });

  // Mutations
  const syncAdvMut = useMutation({
    mutationFn: () => api.syncCyberAdvisories(),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["cyber-advisories"] });
      qc.invalidateQueries({ queryKey: ["cyber-summary"] });
      pushToast(
        `Radar CVE synchronisé : ${res.fetched} avis analysés, ${res.inserted} nouveaux, ${res.matched_stack_count} ciblant votre parc.`,
        res.errors.length > 0 ? "warning" : "success"
      );
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const addStackMut = useMutation({
    mutationFn: () =>
      api.addCyberWatchStack({
        name: stackName.trim(),
        vendor: stackVendor.trim(),
        category: stackCategory.trim(),
        keywords: stackKeywords
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
      }),
    onSuccess: () => {
      setStackName("");
      setStackVendor("");
      setStackKeywords("");
      qc.invalidateQueries({ queryKey: ["cyber-watch-stack"] });
      qc.invalidateQueries({ queryKey: ["cyber-advisories"] });
      qc.invalidateQueries({ queryKey: ["cyber-summary"] });
      pushToast("Technologie ajoutée au parc surveillé (avis recalculés).", "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const delStackMut = useMutation({
    mutationFn: (id: number) => api.deleteCyberWatchStack(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["cyber-watch-stack"] });
      qc.invalidateQueries({ queryKey: ["cyber-advisories"] });
      qc.invalidateQueries({ queryKey: ["cyber-summary"] });
      pushToast("Technologie retirée du parc surveillé.", "info");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const backfillIocMut = useMutation({
    mutationFn: () => api.backfillCyberIocs(600),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["cyber-iocs"] });
      qc.invalidateQueries({ queryKey: ["cyber-summary"] });
      pushToast(
        `${res.scanned_articles} dépêches scannées : ${res.new_iocs_inserted} nouvel(aux) IOC extrait(s) (total ${res.total_iocs}).`,
        "success"
      );
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const scanSurfaceMut = useMutation({
    mutationFn: (runCrtSh: boolean) => api.scanCyberSurfaceAlerts(runCrtSh),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["cyber-surface-alerts"] });
      qc.invalidateQueries({ queryKey: ["cyber-summary"] });
      pushToast(
        `Scan terminé : ${res.crt_alerts_inserted} domaine(s) lookalike (crt.sh) + ${res.threat_claims_inserted} revendication(s) cyber.`,
        res.errors.length > 0 ? "warning" : "success"
      );
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const addBrandMut = useMutation({
    mutationFn: () =>
      api.addCyberBrand({
        name: brandName.trim(),
        keyword: brandKw.trim(),
        official_domains: brandDomains
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        category: brandCategory.trim(),
      }),
    onSuccess: () => {
      setBrandName("");
      setBrandKw("");
      setBrandDomains("");
      qc.invalidateQueries({ queryKey: ["cyber-brands"] });
      qc.invalidateQueries({ queryKey: ["cyber-summary"] });
      pushToast("Institution ajoutée à la surveillance passive .dj.", "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const delBrandMut = useMutation({
    mutationFn: (id: number) => api.deleteCyberBrand(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["cyber-brands"] });
      qc.invalidateQueries({ queryKey: ["cyber-summary"] });
      pushToast("Institution retirée de la surveillance.", "info");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const alertStatusMut = useMutation({
    mutationFn: ({ id, status }: { id: number; status: "open" | "confirmed" | "false_positive" | "dismissed" }) =>
      api.updateCyberSurfaceAlertStatus(id, status),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["cyber-surface-alerts"] });
      qc.invalidateQueries({ queryKey: ["cyber-summary"] });
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const inspectFileMut = useMutation({
    mutationFn: (file: File) => {
      const fd = new FormData();
      fd.append("file", file);
      return api.inspectUploadedFile(fd);
    },
    onSuccess: (res) => {
      setFileReport(res);
      pushToast("Analyse forensique locale terminée.", "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const verifySealMut = useMutation({
    mutationFn: (sealId: number) => api.verifyEvidenceSeal(sealId),
    onSuccess: (res) => {
      setVerifyBySeal((prev) => ({ ...prev, [res.seal_id]: res }));
      pushToast(res.reason, res.valid ? "success" : "error");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const opsecPatchMut = useMutation({
    mutationFn: (payload: { sovereign_strict_mode?: boolean; media_proxy_enabled?: boolean }) =>
      api.updateOpsecSettings(payload),
    onSuccess: (res) => {
      setOpsecState(res.sovereign_strict_mode, res.media_proxy_enabled);
      qc.invalidateQueries({ queryKey: ["opsec-status"] });
      qc.invalidateQueries({ queryKey: ["cyber-summary"] });
      qc.invalidateQueries({ queryKey: ["audit-logs-cyber"] });
      qc.invalidateQueries({ queryKey: ["ai-status"] });
      pushToast("Posture OPSEC mise à jour et consignée au journal SHA-256.", "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const verifyChainMut = useMutation({
    mutationFn: () => api.verifyAuditChain(),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["opsec-status"] });
      qc.invalidateQueries({ queryKey: ["cyber-summary"] });
      pushToast(
        res.valid
          ? `Chaîne d'audit SHA-256 intègre (${res.verified_entries}/${res.total_entries} entrées vérifiées).`
          : `ALERTE : rupture d'intégrité détectée à l'entrée #${res.broken_at_id} !`,
        res.valid ? "success" : "error"
      );
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const enrichIocMut = useMutation({
    mutationFn: ({ ioc_type, value }: { ioc_type: string; value: string }) =>
      api.enrichIndicator({ ioc_type, value }),
    onSuccess: (res) => {
      setEnrichedIoc(res);
      pushToast(`Enrichissement ${res.ioc_type.toUpperCase()} : score ${res.risk_score}/100 (${res.risk_level}).`, res.risk_score >= 45 ? "warning" : "info");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const copyText = async (txt: string, label = "Indicateur défangé copié.") => {
    try {
      await navigator.clipboard.writeText(txt);
      pushToast(label, "info");
    } catch {
      pushToast("Copie presse-papiers impossible.", "warning");
    }
  };

  const summary = summaryQuery.data;

  const iocExportQuery = () => {
    const sp = new URLSearchParams();
    if (iocType !== "all") sp.set("ioc_type", iocType);
    if (iocQuery.trim()) sp.set("q", iocQuery.trim());
    return sp.toString();
  };

  return (
    <main className="flex-1 overflow-y-auto bg-transparent p-4 md:p-6">
      <div className="max-w-7xl mx-auto space-y-5">
        {/* En-tête Institutionnel Cellule Cyber & SOCMINT SDAT V9.5 */}
        <div className="ov-surface rounded-xl p-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-[10px] font-extrabold uppercase tracking-[0.14em] text-sky-400">
              Cellule Cyber &amp; Renseignement Numérique · SDAT
            </div>
            <h1 className="text-lg font-extrabold text-white flex items-center gap-2 mt-0.5">
              <ShieldAlert className="h-5 w-5 text-cyan-400" aria-hidden="true" />
              Console Cyber, SOCMINT &amp; Forensique — V9.5
            </h1>
            <p className="text-xs text-slate-400 mt-0.5">
              Suite souveraine 100 % CPU : SOCMINT &amp; Pages Facebook (coffre médias SHA-256 + Identity Drift), Anti-Avatar YuNet/FFT/C2PA, Vérif Image/Vidéo, Sanctions ONU offline, Radar CVE &amp; OPSEC.
            </p>
          </div>
          {summary && (
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span
                className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 font-semibold ${
                  summary.audit_chain_valid
                    ? "border-emerald-500/40 bg-emerald-950/35 text-emerald-200"
                    : "border-rose-500/60 bg-rose-950/50 text-rose-200"
                }`}
              >
                <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                {summary.audit_chain_valid ? "Audit SHA-256 intègre" : "Rupture audit !"}
              </span>
              {summary.sovereign_strict_mode && (
                <span className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-950/40 px-2.5 py-1 font-bold text-amber-200">
                  <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                  Mode Souverain Strict
                </span>
              )}
            </div>
          )}
        </div>

        {/* Bandeau KPI synthétique avec indicateurs numériques tabulaires */}
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5 ov-tabular">
          <button
            type="button"
            onClick={() => setTab("videos")}
            className={`text-left rounded-xl border border-t-2 p-3 transition-all ${
              tab === "videos" ? "border-cyan-500/60 border-t-cyan-400 bg-cyan-950/25" : "ov-card border-t-sky-500/50"
            }`}
          >
            <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Vidéos HD</div>
            <div className="mt-1 flex items-baseline gap-2">
              <span className="text-xl font-extrabold text-white">{summary?.videos_total ?? 0}</span>
              <span className="text-[11px] text-cyan-300">SHA-256</span>
            </div>
          </button>

          <button
            type="button"
            onClick={() => setTab("radar")}
            className={`text-left rounded-xl border border-t-2 p-3 transition-all ${
              tab === "radar" ? "border-cyan-500/60 border-t-rose-400 bg-cyan-950/25" : "ov-card border-t-rose-500/50"
            }`}
          >
            <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">CVE / Ransomware</div>
            <div className="mt-1 flex items-baseline gap-2">
              <span className="text-xl font-extrabold text-white">{summary?.advisories_total ?? 0}</span>
              <span className="text-[11px] font-semibold text-rose-300">{summary?.advisories_matched ?? 0} parc</span>
            </div>
          </button>

          <button
            type="button"
            onClick={() => setTab("iocs")}
            className={`text-left rounded-xl border border-t-2 p-3 transition-all ${
              tab === "iocs" ? "border-cyan-500/60 border-t-cyan-400 bg-cyan-950/25" : "ov-card border-t-cyan-500/50"
            }`}
          >
            <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">IOC Défangés</div>
            <div className="mt-1 flex items-baseline gap-2">
              <span className="text-xl font-extrabold text-white">{summary?.iocs_total ?? 0}</span>
              <span className="text-[11px] text-cyan-300">STIX / MISP</span>
            </div>
          </button>

          <button
            type="button"
            onClick={() => setTab("sanctions")}
            className={`text-left rounded-xl border border-t-2 p-3 transition-all ${
              tab === "sanctions" ? "border-cyan-500/60 border-t-amber-400 bg-cyan-950/25" : "ov-card border-t-amber-500/50"
            }`}
          >
            <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Sanctions ONU</div>
            <div className="mt-1 flex items-baseline gap-2">
              <span className="text-xl font-extrabold text-white">{summary?.sanctions_total ?? 0}</span>
              <span className="text-[11px] text-amber-300">Offline</span>
            </div>
          </button>

          <button
            type="button"
            onClick={() => setTab("surface")}
            className={`text-left rounded-xl border border-t-2 p-3 transition-all ${
              tab === "surface" ? "border-cyan-500/60 border-t-orange-400 bg-cyan-950/25" : "ov-card border-t-orange-500/50"
            }`}
          >
            <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Surface .dj</div>
            <div className="mt-1 flex items-baseline gap-2">
              <span className="text-xl font-extrabold text-white">{summary?.surface_alerts_open ?? 0}</span>
              <span className="text-[11px] text-amber-300">ouverte(s)</span>
            </div>
          </button>

          <button
            type="button"
            onClick={() => setTab("evidence")}
            className={`text-left rounded-xl border border-t-2 p-3 transition-all ${
              tab === "evidence" ? "border-cyan-500/60 border-t-emerald-400 bg-cyan-950/25" : "ov-card border-t-emerald-500/50"
            }`}
          >
            <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Preuves Scellées</div>
            <div className="mt-1 flex items-baseline gap-2">
              <span className="text-xl font-extrabold text-white">{summary?.evidence_seals_total ?? 0}</span>
              <span className="text-[11px] text-emerald-300">SHA-256</span>
            </div>
          </button>
        </div>

        {/* Navigation ateliers regroupée par 2 domaines opérationnels */}
        <div className="ov-surface rounded-xl p-2.5 grid grid-cols-1 xl:grid-cols-2 gap-2.5">
          <div className="space-y-1.5">
            <div className="px-1 text-[9.5px] font-extrabold uppercase tracking-[0.14em] text-sky-400/90">
              OSINT · Médias · SOCMINT
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              {(
                [
                  { id: "verify", label: "Vérif Image / Vidéo", icon: ScanSearch },
                  { id: "socmint", label: "SOCMINT & Anti-Avatar", icon: UserSearch },
                  { id: "videos", label: "Capture Vidéo HD", icon: Film },
                  { id: "pivot", label: "Pivot & Dorks", icon: Compass },
                  { id: "sanctions", label: "Sanctions ONU", icon: Scale },
                ] as const
              ).map(({ id, label, icon: Icon }) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => setTab(id)}
                  aria-pressed={tab === id}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold transition-colors ${
                    tab === id
                      ? "bg-sky-500/20 text-sky-100 border border-sky-400/50"
                      : "text-slate-300 hover:bg-slate-800/80 hover:text-white border border-transparent"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  <span>{label}</span>
                </button>
              ))}
            </div>
          </div>

          <div className="space-y-1.5 xl:border-l xl:border-slate-800/90 xl:pl-3">
            <div className="px-1 text-[9.5px] font-extrabold uppercase tracking-[0.14em] text-cyan-400/90">
              CTI · Forensique · Gouvernance OPSEC
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              {(
                [
                  { id: "radar", label: "Radar CVE", icon: Bug },
                  { id: "iocs", label: "IOC & Corrélation", icon: Terminal },
                  { id: "surface", label: "Surface .dj", icon: GlobeLock },
                  { id: "evidence", label: "Preuves & EXIF", icon: FileSearch },
                  { id: "opsec", label: "OPSEC & Audit", icon: Shield },
                ] as const
              ).map(({ id, label, icon: Icon }) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => setTab(id)}
                  aria-pressed={tab === id}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold transition-colors ${
                    tab === id
                      ? "bg-cyan-500/20 text-cyan-100 border border-cyan-400/50"
                      : "text-slate-300 hover:bg-slate-800/80 hover:text-white border border-transparent"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  <span>{label}</span>
                </button>
              ))}
            </div>
          </div>
        </div>

        {tab === "verify" && <MediaVerifyPanel />}
        {tab === "socmint" && <SocmintAvatarPanel onSwitchToVerifyTab={() => setTab("verify")} />}
        {tab === "videos" && <VideoArchiverPanel />}
        {tab === "pivot" && <OsintPivotPanel />}
        {tab === "sanctions" && <SanctionsOfflinePanel />}

        {/* ==================== ONGLET 1 : RADAR CVE & RANSOMWARE ==================== */}
        {tab === "radar" && (
          <div className="space-y-5">
          <ThreatFeedsSubPanel />
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
            <div className="lg:col-span-2 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-800 bg-slate-900/70 p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <div className="relative">
                    <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" aria-hidden="true" />
                    <input
                      type="search"
                      value={advQuery}
                      onChange={(e) => setAdvQuery(e.target.value)}
                      placeholder="Filtrer CVE, produit, éditeur..."
                      className="rounded-lg border border-slate-700 bg-slate-950 py-1.5 pl-8 pr-3 text-xs text-white placeholder:text-slate-500 w-52"
                    />
                  </div>
                  <select
                    aria-label="Filtrer source CVE"
                    value={advSource}
                    onChange={(e) => setAdvSource(e.target.value)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200"
                  >
                    <option value="all">Toutes sources</option>
                    <option value="cisa_kev">CISA KEV (Exploitées)</option>
                    <option value="cert_fr_alerte">CERT-FR Alertes</option>
                    <option value="cert_fr_avis">CERT-FR Avis</option>
                  </select>
                  <button
                    type="button"
                    aria-pressed={advMatchedOnly}
                    onClick={() => setAdvMatchedOnly((v) => !v)}
                    className={`rounded-lg border px-2.5 py-1.5 text-xs font-semibold ${
                      advMatchedOnly
                        ? "border-rose-500/60 bg-rose-500/20 text-rose-200"
                        : "border-slate-700 bg-slate-950 text-slate-300"
                    }`}
                  >
                    Parc SDAT uniquement ({advisoriesQuery.data?.matched_total ?? 0})
                  </button>
                  <button
                    type="button"
                    aria-pressed={advKevOnly}
                    onClick={() => setAdvKevOnly((v) => !v)}
                    className={`rounded-lg border px-2.5 py-1.5 text-xs font-semibold ${
                      advKevOnly
                        ? "border-amber-500/60 bg-amber-500/20 text-amber-200"
                        : "border-slate-700 bg-slate-950 text-slate-300"
                    }`}
                  >
                    KEV ({advisoriesQuery.data?.kev_total ?? 0})
                  </button>
                </div>

                <button
                  type="button"
                  disabled={syncAdvMut.isPending}
                  onClick={() => syncAdvMut.mutate()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${syncAdvMut.isPending ? "animate-spin" : ""}`} aria-hidden="true" />
                  <span>{syncAdvMut.isPending ? "Synchronisation..." : "Sync CISA KEV + CERT-FR"}</span>
                </button>
              </div>

              {(advisoriesQuery.data?.items || []).length === 0 ? (
                <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-8 text-center text-xs text-slate-400">
                  Aucun avis CVE en base pour ces filtres. Cliquez sur <strong>Sync CISA KEV + CERT-FR</strong> pour charger les vulnérabilités activement exploitées et les alertes CERT-FR.
                </div>
              ) : (
                <div className="space-y-2.5">
                  {(advisoriesQuery.data?.items || []).map((adv) => {
                    const safeUrl = getCleanArticleUrl(adv.url);
                    return (
                      <article
                        key={adv.id}
                        className={`rounded-xl border p-3.5 space-y-2 ${
                          adv.matched_techs.length > 0
                            ? "border-rose-500/45 bg-rose-950/15"
                            : "border-slate-800 bg-slate-900/70"
                        }`}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span
                              className={`rounded px-2 py-0.5 font-bold uppercase ${
                                adv.is_kev
                                  ? "bg-rose-600/30 text-rose-200 border border-rose-500/50"
                                  : adv.source === "cert_fr_alerte"
                                    ? "bg-amber-600/30 text-amber-200 border border-amber-500/50"
                                    : "bg-sky-600/25 text-sky-200 border border-sky-500/40"
                              }`}
                            >
                              {adv.is_kev ? "CISA KEV" : adv.source === "cert_fr_alerte" ? "CERT-FR ALERTE" : "CERT-FR AVIS"}
                            </span>
                            <span className="font-mono font-bold text-slate-200">{adv.advisory_id}</span>
                            {adv.due_date && (
                              <span className="text-amber-300 font-semibold">Échéance : {adv.due_date}</span>
                            )}
                          </div>
                          <span className="text-slate-400">{formatRelativeTime(adv.published_at)}</span>
                        </div>

                        <h3 className="text-xs font-bold text-white leading-snug">{adv.title}</h3>
                        {adv.summary && <p className="text-[11px] text-slate-300 line-clamp-3">{adv.summary}</p>}

                        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                          <div className="flex flex-wrap items-center gap-1.5">
                            {adv.matched_techs.map((tech) => (
                              <span
                                key={tech}
                                className="rounded-md bg-rose-500/25 border border-rose-500/50 px-2 py-0.5 text-[10px] font-bold text-rose-100"
                              >
                                Parc : {tech}
                              </span>
                            ))}
                            {adv.cve_ids.slice(0, 6).map((cve) => (
                              <span
                                key={cve}
                                className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-cyan-300"
                              >
                                {cve}
                              </span>
                            ))}
                          </div>
                          {safeUrl !== "#" && (
                            <a
                              href={safeUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center gap-1 text-[11px] font-semibold text-cyan-300 hover:underline"
                            >
                              <span>Bulletin</span>
                              <ExternalLink className="h-3 w-3" aria-hidden="true" />
                            </a>
                          )}
                        </div>
                      </article>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Colonne droite : Parc technologique surveillé */}
            <aside className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3 h-fit">
              <h2 className="text-xs font-extrabold uppercase tracking-wider text-cyan-300">
                Parc Technologique Surveillé ({stackQuery.data?.length ?? 0})
              </h2>
              <p className="text-[11px] text-slate-400">
                Toute vulnérabilité CISA KEV ou CERT-FR contenant ces mots-clés remonte automatiquement en priorité critique.
              </p>

              <div className="space-y-1.5 max-h-80 overflow-y-auto pr-1">
                {(stackQuery.data || []).map((st) => (
                  <div
                    key={st.id}
                    className="rounded-lg border border-slate-800 bg-slate-950/80 px-2.5 py-2 flex items-start justify-between gap-2"
                  >
                    <div className="min-w-0">
                      <div className="text-xs font-bold text-slate-100 truncate">{st.name}</div>
                      <div className="text-[10px] text-slate-400">
                        {st.category} · <span className="font-mono text-slate-300">{st.keywords.join(", ")}</span>
                      </div>
                    </div>
                    {analystRole === "chief" && (
                      <button
                        type="button"
                        onClick={() => delStackMut.mutate(st.id)}
                        aria-label={`Supprimer ${st.name}`}
                        className="p-1 text-slate-500 hover:text-rose-400"
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                    )}
                  </div>
                ))}
              </div>

              {analystRole === "chief" ? (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (stackName.trim()) addStackMut.mutate();
                  }}
                  className="border-t border-slate-800 pt-3 space-y-2"
                >
                  <div className="text-[11px] font-bold text-slate-300">Ajouter une technologie (Chef)</div>
                  <input
                    type="text"
                    required
                    value={stackName}
                    onChange={(e) => setStackName(e.target.value)}
                    placeholder="Nom (ex: Palo Alto PAN-OS)"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
                  />
                  <div className="grid grid-cols-2 gap-2">
                    <input
                      type="text"
                      value={stackVendor}
                      onChange={(e) => setStackVendor(e.target.value)}
                      placeholder="Éditeur"
                      className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
                    />
                    <input
                      type="text"
                      value={stackCategory}
                      onChange={(e) => setStackCategory(e.target.value)}
                      placeholder="Catégorie"
                      className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
                    />
                  </div>
                  <input
                    type="text"
                    value={stackKeywords}
                    onChange={(e) => setStackKeywords(e.target.value)}
                    placeholder="Mots-clés virgules (pan-os, globalprotect)"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
                  />
                  <button
                    type="submit"
                    disabled={addStackMut.isPending}
                    className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg bg-cyan-600 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
                  >
                    <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                    Ajouter au parc
                  </button>
                </form>
              ) : (
                <p className="text-[10px] text-amber-300/90 border-t border-slate-800 pt-2">
                  Passez en rôle <strong>Chef de Service</strong> (bouton profil en haut à droite) pour modifier le parc surveillé.
                </p>
              )}
            </aside>
          </div>
          </div>
        )}

        {/* ==================== ONGLET 2 : IOC & CORRÉLATION ==================== */}
        {tab === "iocs" && (
          <div className="space-y-4">
            <CorrelationSubPanel />
            {enrichedIoc && (
              <div className="rounded-xl border border-violet-500/45 bg-violet-950/20 p-3.5 space-y-2 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Sparkles className="h-4 w-4 text-violet-300" aria-hidden="true" />
                    <strong className="text-white">Enrichissement :</strong>
                    <code className="font-mono text-cyan-200">{enrichedIoc.value_defanged}</code>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="rounded bg-slate-900 border border-violet-500/40 px-2 py-0.5 font-bold text-violet-200">
                      Risque {enrichedIoc.risk_score}/100 ({enrichedIoc.risk_level})
                    </span>
                    <button type="button" onClick={() => setEnrichedIoc(null)} className="text-slate-400 hover:text-white text-[11px]">
                      Fermer
                    </button>
                  </div>
                </div>
                <p className="text-[11px] text-slate-200">{enrichedIoc.summary}</p>
                {enrichedIoc.data.explorers && enrichedIoc.data.explorers.length > 0 && (
                  <div className="flex flex-wrap gap-2">
                    {enrichedIoc.data.explorers.map((ex, idx) => (
                      <a
                        key={idx}
                        href={getCleanArticleUrl(ex.url)}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-950 px-2 py-0.5 text-[10px] text-cyan-200 hover:border-cyan-400"
                      >
                        {ex.label} <ExternalLink className="h-2.5 w-2.5" aria-hidden="true" />
                      </a>
                    ))}
                  </div>
                )}
              </div>
            )}
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-800 bg-slate-900/70 p-3">
              <div className="flex flex-wrap items-center gap-2">
                <div className="relative">
                  <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" aria-hidden="true" />
                  <input
                    type="search"
                    value={iocQuery}
                    onChange={(e) => setIocQuery(e.target.value)}
                    placeholder="Rechercher IOC, CVE, IP, hash, crypto..."
                    className="rounded-lg border border-slate-700 bg-slate-950 py-1.5 pl-8 pr-3 text-xs text-white placeholder:text-slate-500 w-60"
                  />
                </div>
                <select
                  aria-label="Filtrer par type d'IOC"
                  value={iocType}
                  onChange={(e) => setIocType(e.target.value)}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200"
                >
                  <option value="all">Tous types ({iocsQuery.data?.total ?? 0})</option>
                  {Object.entries(IOC_TYPE_LABELS).map(([k, meta]) => (
                    <option key={k} value={k}>
                      {meta.label} ({iocsQuery.data?.counts_by_type?.[k] ?? 0})
                    </option>
                  ))}
                </select>
              </div>

              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  disabled={backfillIocMut.isPending}
                  onClick={() => backfillIocMut.mutate()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-950/40 px-3 py-1.5 text-xs font-semibold text-cyan-200 hover:bg-cyan-900/40 disabled:opacity-50"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${backfillIocMut.isPending ? "animate-spin" : ""}`} aria-hidden="true" />
                  Scanner dépêches récentes
                </button>
                <a
                  href={`/api/cyber/iocs/export?format=csv${iocExportQuery() ? `&${iocExportQuery()}` : ""}`}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-800"
                >
                  <Download className="h-3.5 w-3.5" aria-hidden="true" />
                  CSV
                </a>
                <a
                  href={`/api/cyber/iocs/export?format=stix${iocExportQuery() ? `&${iocExportQuery()}` : ""}`}
                  className="inline-flex items-center gap-1 rounded-lg bg-violet-600 px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-violet-500"
                >
                  <Download className="h-3.5 w-3.5" aria-hidden="true" />
                  STIX 2.1
                </a>
                <a
                  href={`/api/cyber/iocs/export?format=misp${iocExportQuery() ? `&${iocExportQuery()}` : ""}`}
                  className="inline-flex items-center gap-1 rounded-lg bg-sky-600 px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-sky-500"
                >
                  <Download className="h-3.5 w-3.5" aria-hidden="true" />
                  MISP JSON
                </a>
              </div>
            </div>

            <div className="rounded-xl border border-slate-800 bg-slate-900/70 overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-800 bg-slate-950/70 text-[10px] uppercase tracking-wider text-slate-400">
                  <tr>
                    <th className="px-3 py-2.5">Type</th>
                    <th className="px-3 py-2.5">Indicateur défangé (sûr)</th>
                    <th className="px-3 py-2.5">Source / Contexte</th>
                    <th className="px-3 py-2.5">Vu</th>
                    <th className="px-3 py-2.5 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70">
                  {(iocsQuery.data?.items || []).length === 0 ? (
                    <tr>
                      <td colSpan={5} className="px-4 py-8 text-center text-slate-400">
                        Aucun IOC indexé pour ce filtre. Cliquez sur <strong>Scanner dépêches récentes</strong> pour lancer l&apos;extraction déterministe.
                      </td>
                    </tr>
                  ) : (
                    (iocsQuery.data?.items || []).map((ioc) => {
                      const meta = IOC_TYPE_LABELS[ioc.ioc_type] || {
                        label: ioc.ioc_type.toUpperCase(),
                        color: "bg-slate-800 text-slate-200 border-slate-700",
                      };
                      return (
                        <tr key={ioc.id} className="hover:bg-slate-800/35">
                          <td className="px-3 py-2.5 whitespace-nowrap">
                            <span className={`rounded border px-1.5 py-0.5 text-[10px] font-bold ${meta.color}`}>
                              {meta.label}
                            </span>
                          </td>
                          <td className="px-3 py-2.5 font-mono text-[11px] text-cyan-200 break-all max-w-xs">
                            {ioc.value_defanged}
                          </td>
                          <td className="px-3 py-2.5 max-w-md">
                            <div className="text-[11px] font-semibold text-slate-200 truncate">
                              {ioc.source_name || "OSINT"} {ioc.article_title ? `— ${ioc.article_title}` : ""}
                            </div>
                            <div className="text-[10px] text-slate-400 line-clamp-1">{ioc.context_snippet}</div>
                          </td>
                          <td className="px-3 py-2.5 whitespace-nowrap text-[11px] text-slate-400">
                            {formatRelativeTime(ioc.first_seen_at)}
                          </td>
                          <td className="px-3 py-2.5 whitespace-nowrap text-right">
                            <div className="inline-flex items-center gap-1">
                              <button
                                type="button"
                                disabled={enrichIocMut.isPending}
                                onClick={() => enrichIocMut.mutate({ ioc_type: ioc.ioc_type, value: ioc.value_raw })}
                                title="Enrichir cet indicateur (DNS/RDAP/Abuse.ch/Blockchain)"
                                className="rounded border border-violet-500/40 bg-violet-950/35 px-2 py-0.5 text-[10px] font-semibold text-violet-200 hover:bg-violet-900/50 disabled:opacity-50"
                              >
                                Enrichir
                              </button>
                              <button
                                type="button"
                                onClick={() => copyText(ioc.value_defanged)}
                                title="Copier l'IOC défangé"
                                className="rounded p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
                              >
                                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                              </button>
                              {ioc.article_id && (
                                <button
                                  type="button"
                                  onClick={() => {
                                    setActiveSection("desk");
                                    selectArticle(ioc.article_id!);
                                  }}
                                  className="rounded border border-slate-700 px-2 py-0.5 text-[10px] font-semibold text-sky-300 hover:bg-slate-800"
                                >
                                  Dépêche
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* ==================== ONGLET 3 : SURFACE .DJ & ANTI-PHISHING ==================== */}
        {tab === "surface" && (
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
            <div className="lg:col-span-2 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-800 bg-slate-900/70 p-3">
                <div className="flex items-center gap-2">
                  <select
                    aria-label="Filtrer par statut d'alerte"
                    value={surfaceStatus}
                    onChange={(e) => setSurfaceStatus(e.target.value)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200"
                  >
                    <option value="open">Ouvertes ({surfaceAlertsQuery.data?.open_count ?? 0})</option>
                    <option value="confirmed">Confirmées</option>
                    <option value="false_positive">Faux positifs</option>
                    <option value="all">Toutes ({surfaceAlertsQuery.data?.total ?? 0})</option>
                  </select>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={scanSurfaceMut.isPending}
                    onClick={() => scanSurfaceMut.mutate(false)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-800 disabled:opacity-50"
                  >
                    Scan local revendications
                  </button>
                  <button
                    type="button"
                    disabled={scanSurfaceMut.isPending}
                    onClick={() => scanSurfaceMut.mutate(true)}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
                  >
                    <RefreshCw className={`h-3.5 w-3.5 ${scanSurfaceMut.isPending ? "animate-spin" : ""}`} aria-hidden="true" />
                    <span>{scanSurfaceMut.isPending ? "Scan passif crt.sh..." : "Scan passif crt.sh + Menaces"}</span>
                  </button>
                </div>
              </div>

              {(surfaceAlertsQuery.data?.items || []).length === 0 ? (
                <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-8 text-center text-xs text-slate-400">
                  Aucune alerte de surface pour ce statut. Lancez un <strong>Scan passif crt.sh</strong> (Certificate Transparency sans scan actif) pour détecter les domaines sosies visant vos institutions `.dj`.
                </div>
              ) : (
                <div className="space-y-2.5">
                  {(surfaceAlertsQuery.data?.items || []).map((al) => (
                    <div
                      key={al.id}
                      className={`rounded-xl border p-3.5 space-y-2 ${
                        al.severity === "critical"
                          ? "border-rose-500/45 bg-rose-950/15"
                          : "border-slate-800 bg-slate-900/75"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span
                            className={`rounded px-2 py-0.5 font-bold uppercase ${
                              al.alert_type === "crt_lookalike"
                                ? "bg-amber-500/20 text-amber-200 border border-amber-500/40"
                                : "bg-rose-500/20 text-rose-200 border border-rose-500/40"
                            }`}
                          >
                            {al.alert_type === "crt_lookalike" ? "Phishing / Certificat crt.sh" : "Revendication Cyber"}
                          </span>
                          <span className="font-bold text-white">{al.brand_name}</span>
                          <span className="text-slate-400">· {al.issuer_or_group}</span>
                        </div>
                        <span className="text-slate-400">{formatRelativeTime(al.detected_at)}</span>
                      </div>

                      <div className="flex items-center justify-between gap-2">
                        <code className="font-mono text-xs text-cyan-300 break-all">{al.indicator_defanged}</code>
                        <button
                          type="button"
                          onClick={() => copyText(al.indicator_defanged)}
                          className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-white shrink-0"
                          title="Copier indicateur défangé"
                        >
                          <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                        </button>
                      </div>
                      <p className="text-[11px] text-slate-300">{al.detail}</p>

                      <div className="flex flex-wrap items-center gap-1.5 pt-1">
                        {al.status !== "confirmed" && (
                          <button
                            type="button"
                            onClick={() => alertStatusMut.mutate({ id: al.id, status: "confirmed" })}
                            className="rounded-md bg-rose-600/80 px-2.5 py-1 text-[10px] font-bold text-white hover:bg-rose-500"
                          >
                            Confirmer menace
                          </button>
                        )}
                        {al.status !== "false_positive" && (
                          <button
                            type="button"
                            onClick={() => alertStatusMut.mutate({ id: al.id, status: "false_positive" })}
                            className="rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1 text-[10px] font-semibold text-slate-300 hover:bg-slate-800"
                          >
                            Faux positif
                          </button>
                        )}
                        {al.status !== "open" && (
                          <button
                            type="button"
                            onClick={() => alertStatusMut.mutate({ id: al.id, status: "open" })}
                            className="rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1 text-[10px] font-semibold text-slate-300 hover:bg-slate-800"
                          >
                            Rouvrir
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <aside className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3 h-fit">
              <h2 className="text-xs font-extrabold uppercase tracking-wider text-cyan-300">
                Institutions &amp; Marques .dj ({brandsQuery.data?.length ?? 0})
              </h2>
              <div className="space-y-1.5 max-h-80 overflow-y-auto pr-1">
                {(brandsQuery.data || []).map((b) => (
                  <div
                    key={b.id}
                    className="rounded-lg border border-slate-800 bg-slate-950/80 px-2.5 py-2 flex items-start justify-between gap-2"
                  >
                    <div className="min-w-0">
                      <div className="text-xs font-bold text-slate-100 truncate">{b.name}</div>
                      <div className="text-[10px] text-slate-400">
                        Mot-clé : <span className="font-mono text-cyan-300">{b.keyword}</span>
                      </div>
                      <div className="text-[10px] text-slate-500 truncate">
                        Officiels : {b.official_domains.join(", ") || "—"}
                      </div>
                    </div>
                    {analystRole === "chief" && (
                      <button
                        type="button"
                        onClick={() => delBrandMut.mutate(b.id)}
                        aria-label={`Supprimer ${b.name}`}
                        className="p-1 text-slate-500 hover:text-rose-400"
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                    )}
                  </div>
                ))}
              </div>

              {analystRole === "chief" && (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (brandName.trim() && brandKw.trim()) addBrandMut.mutate();
                  }}
                  className="border-t border-slate-800 pt-3 space-y-2"
                >
                  <div className="text-[11px] font-bold text-slate-300">Surveiller une entité (Chef)</div>
                  <input
                    type="text"
                    required
                    value={brandName}
                    onChange={(e) => setBrandName(e.target.value)}
                    placeholder="Nom (ex: Douanes de Djibouti)"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
                  />
                  <div className="grid grid-cols-2 gap-2">
                    <input
                      type="text"
                      required
                      value={brandKw}
                      onChange={(e) => setBrandKw(e.target.value)}
                      placeholder="Mot-clé DNS (douanes)"
                      className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
                    />
                    <input
                      type="text"
                      value={brandCategory}
                      onChange={(e) => setBrandCategory(e.target.value)}
                      placeholder="Catégorie"
                      className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
                    />
                  </div>
                  <input
                    type="text"
                    value={brandDomains}
                    onChange={(e) => setBrandDomains(e.target.value)}
                    placeholder="Domaines officiels exclus (douanes.dj)"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
                  />
                  <button
                    type="submit"
                    disabled={addBrandMut.isPending}
                    className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg bg-cyan-600 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
                  >
                    <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                    Ajouter à la veille .dj
                  </button>
                </form>
              )}
            </aside>
          </div>
        )}

        {/* ==================== ONGLET 4 : PREUVES SHA-256 & FORENSIQUE EXIF/PDF ==================== */}
        {tab === "evidence" && (
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
            {/* Coffre des scellés probatoires */}
            <div className="lg:col-span-2 space-y-3">
              <div className="flex items-center justify-between">
                <h2 className="text-xs font-extrabold uppercase tracking-wider text-emerald-300">
                  Coffre des Scellés Probatoires SHA-256 ({evidenceQuery.data?.length ?? 0})
                </h2>
                <span className="text-[11px] text-slate-400">
                  Protégés contre toute purge automatique • Scellez depuis le volet lecteur d&apos;une dépêche.
                </span>
              </div>

              {(evidenceQuery.data || []).length === 0 ? (
                <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-8 text-center text-xs text-slate-400">
                  Aucun scellé probatoire enregistré. Ouvrez une dépêche sur le <strong>Desk</strong> et cliquez sur <strong>Sceller preuve (SHA-256)</strong> pour figer un bundle vérifiable + certificat A4.
                </div>
              ) : (
                <div className="space-y-2.5">
                  {(evidenceQuery.data || []).map((seal) => {
                    const verif = verifyBySeal[seal.id];
                    return (
                      <div key={seal.id} className="rounded-xl border border-slate-800 bg-slate-900/75 p-3.5 space-y-2">
                        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                          <div className="flex items-center gap-2">
                            <span className="rounded bg-emerald-500/20 border border-emerald-500/40 px-2 py-0.5 font-mono font-bold text-emerald-200">
                              {seal.seal_code}
                            </span>
                            <span className="text-slate-300 font-semibold">{seal.source_name || "OSINT"}</span>
                            <span className="text-slate-500">· par {seal.captured_by}</span>
                          </div>
                          <span className="text-slate-400">{formatFullDate(seal.created_at)}</span>
                        </div>

                        <div className="text-xs font-bold text-white">{seal.title}</div>

                        <div className="rounded-lg bg-slate-950 border border-slate-800 px-2.5 py-1.5 font-mono text-[10px] text-cyan-300 break-all">
                          SHA-256 : {seal.bundle_sha256}
                        </div>

                        {verif && (
                          <div
                            className={`rounded-lg border px-2.5 py-1.5 text-[11px] font-semibold flex items-center gap-1.5 ${
                              verif.valid
                                ? "border-emerald-500/40 bg-emerald-950/35 text-emerald-200"
                                : "border-rose-500/50 bg-rose-950/45 text-rose-200"
                            }`}
                          >
                            {verif.valid ? (
                              <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                            ) : (
                              <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                            )}
                            <span>{verif.reason}</span>
                          </div>
                        )}

                        <div className="flex flex-wrap items-center gap-2 pt-1">
                          <button
                            type="button"
                            disabled={verifySealMut.isPending}
                            onClick={() => verifySealMut.mutate(seal.id)}
                            className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-950/30 px-2.5 py-1 text-[11px] font-semibold text-emerald-200 hover:bg-emerald-900/40"
                          >
                            <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                            Vérifier intégrité SHA-256
                          </button>
                          <a
                            href={`/api/evidence/${seal.id}/certificate`}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 rounded-lg bg-sky-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-sky-500"
                          >
                            <Printer className="h-3.5 w-3.5" aria-hidden="true" />
                            Certificat A4 / PDF
                          </a>
                          <button
                            type="button"
                            onClick={() => copyText(seal.bundle_sha256, "Empreinte SHA-256 copiée.")}
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] text-slate-300 hover:bg-slate-800"
                          >
                            <Copy className="h-3 w-3" aria-hidden="true" />
                            Copier SHA-256
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Laboratoire Forensique Local (Image EXIF / PDF / Office) + Chronolocalisation Solaire */}
            <aside className="space-y-4 h-fit">
              <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
              <h2 className="text-xs font-extrabold uppercase tracking-wider text-amber-300 flex items-center gap-1.5">
                <FileSearch className="h-4 w-4" aria-hidden="true" />
                Laboratoire EXIF, PDF &amp; Office (100 % Local)
              </h2>
              <p className="text-[11px] text-slate-400">
                Déposez une photo (JPEG/PNG/WebP), un <strong>PDF</strong>, un <strong>Word (.docx)</strong> ou un <strong>Excel (.xlsx)</strong> pour extraire métadonnées cachées (GPS, auteur, dernier modificateur, logiciel) et IOC sans sortie réseau.
              </p>

              <label className="flex flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-700 bg-slate-950/70 p-4 text-center cursor-pointer hover:border-cyan-500/60 transition-colors">
                <Upload className="h-5 w-5 text-cyan-400 mb-1.5" aria-hidden="true" />
                <span className="text-xs font-semibold text-slate-200">
                  {inspectFileMut.isPending ? "Analyse en cours..." : "Sélectionner Image, PDF, .docx ou .xlsx"}
                </span>
                <span className="text-[10px] text-slate-500 mt-0.5">Max 12 Mo · Traitement local CPU</span>
                <input
                  type="file"
                  accept="image/*,.pdf,.docx,.xlsx,application/pdf"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) inspectFileMut.mutate(f);
                    e.target.value = "";
                  }}
                />
              </label>

              {fileReport && (
                <div className="rounded-xl border border-slate-800 bg-slate-950 p-3 space-y-2 text-[11px]">
                  <div className="flex items-center justify-between">
                    <span className="font-bold text-white truncate">{fileReport.filename || "Pièce analysée"}</span>
                    <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-bold uppercase text-cyan-300">
                      {fileReport.kind}
                    </span>
                  </div>
                  <div className="font-mono text-[10px] text-slate-400 break-all">
                    SHA-256 : {fileReport.sha256}
                  </div>

                  {fileReport.kind === "image" ? (
                    <div className="space-y-1 text-slate-300">
                      <div>Dimensions : {fileReport.width}×{fileReport.height} ({fileReport.format})</div>
                      <div>Appareil : {[fileReport.camera_make, fileReport.camera_model].filter(Boolean).join(" ") || "Absent (EXIF nettoyé)"}</div>
                      {fileReport.software && <div>Logiciel : <strong className="text-amber-300">{fileReport.software}</strong></div>}
                      {fileReport.datetime_original && <div>Prise de vue : <strong>{fileReport.datetime_original}</strong></div>}
                      {fileReport.gps_lat !== null && fileReport.gps_lon !== null && (
                        <div className="text-emerald-300 font-semibold">
                          GPS : {fileReport.gps_lat}, {fileReport.gps_lon}
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="space-y-1 text-slate-300">
                      <div>Pages : {fileReport.page_count} {fileReport.is_encrypted ? "(Chiffré)" : ""}</div>
                      {fileReport.metadata.author && <div>Auteur : <strong className="text-amber-300">{fileReport.metadata.author}</strong></div>}
                      {fileReport.metadata.creator && <div>Créateur : {fileReport.metadata.creator}</div>}
                      {fileReport.metadata.producer && <div>Producteur : {fileReport.metadata.producer}</div>}
                      {fileReport.metadata.creation_date && <div>Création : {fileReport.metadata.creation_date}</div>}
                      {fileReport.iocs.length > 0 && (
                        <div className="pt-1">
                          <div className="font-bold text-cyan-300 mb-1">IOC détectés ({fileReport.iocs.length}) :</div>
                          <div className="flex flex-wrap gap-1">
                            {fileReport.iocs.slice(0, 10).map((ic, idx) => (
                              <span key={idx} className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-cyan-200">
                                {ic.value_defanged}
                              </span>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  {fileReport.anomalies.length > 0 && (
                    <div className="rounded-lg border border-amber-500/40 bg-amber-950/30 p-2 space-y-1 text-amber-200">
                      {fileReport.anomalies.map((an, i) => (
                        <div key={i}>⚠ {an}</div>
                      ))}
                    </div>
                  )}
                </div>
              )}
              </div>
              <SolarChronoPanel />
            </aside>
          </div>
        )}

        {/* ==================== ONGLET 5 : OPSEC & AUDIT SHA-256 ==================== */}
        {tab === "opsec" && (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
            <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-xs font-extrabold uppercase tracking-wider text-cyan-300">
                  Posture OPSEC &amp; Souveraineté SDAT
                </h2>
                {analystRole !== "chief" && (
                  <span className="text-[10px] text-amber-300">Modifications réservées Chef de Service</span>
                )}
              </div>

              {/* Commutateur Mode Souverain Strict */}
              <div className="rounded-xl border border-amber-500/35 bg-amber-950/15 p-3.5 space-y-2">
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <div className="text-xs font-bold text-white flex items-center gap-1.5">
                      <Lock className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                      Mode Souverain Strict (1 clic)
                    </div>
                    <p className="text-[11px] text-slate-300 mt-0.5">
                      Bloque Gemini/OpenAI cloud, bloque Google Translate non officiel, force la carte en SVG 100 % hors-ligne et verrouille le Proxy Média serveur.
                    </p>
                  </div>
                  <button
                    type="button"
                    disabled={analystRole !== "chief" || opsecPatchMut.isPending}
                    onClick={() =>
                      opsecPatchMut.mutate({
                        sovereign_strict_mode: !opsecQuery.data?.sovereign_strict_mode,
                      })
                    }
                    className={`rounded-lg px-3 py-1.5 text-xs font-bold shrink-0 disabled:opacity-40 ${
                      opsecQuery.data?.sovereign_strict_mode
                        ? "bg-amber-500 text-slate-950 hover:bg-amber-400"
                        : "border border-slate-700 bg-slate-950 text-slate-200 hover:bg-slate-800"
                    }`}
                  >
                    {opsecQuery.data?.sovereign_strict_mode ? "ACTIF (Désactiver)" : "Activer Strict"}
                  </button>
                </div>
              </div>

              {/* Proxy Média anti-fuite IP */}
              <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3.5 flex items-center justify-between gap-3">
                <div>
                  <div className="text-xs font-bold text-slate-100">Proxy Média Serveur Anti-Fuite IP</div>
                  <p className="text-[11px] text-slate-400 mt-0.5">
                    Les images distantes passent par <code className="text-cyan-300">/api/media/proxy</code> (EXIF supprimés, ré-encodage JPEG, {opsecQuery.data?.proxy_cache_files ?? 0} image(s) en cache).
                  </p>
                </div>
                <button
                  type="button"
                  disabled={
                    analystRole !== "chief" ||
                    opsecPatchMut.isPending ||
                    Boolean(opsecQuery.data?.sovereign_strict_mode)
                  }
                  onClick={() =>
                    opsecPatchMut.mutate({
                      media_proxy_enabled: !opsecQuery.data?.media_proxy_enabled,
                    })
                  }
                  className={`rounded-lg px-3 py-1.5 text-xs font-semibold shrink-0 disabled:opacity-40 ${
                    opsecQuery.data?.media_proxy_enabled
                      ? "bg-emerald-600 text-white"
                      : "border border-slate-700 bg-slate-900 text-slate-300"
                  }`}
                >
                  {opsecQuery.data?.media_proxy_enabled ? "Actif" : "Inactif"}
                </button>
              </div>

              {/* Diagnostics réseau & TLS LAN */}
              <div className="grid grid-cols-2 gap-2.5 text-[11px]">
                <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
                  <div className="text-slate-400">Proxy Sortant (VPN/Tor)</div>
                  <div className="font-mono font-bold text-slate-200 mt-0.5">
                    {opsecQuery.data?.outbound_proxy_configured
                      ? opsecQuery.data.outbound_proxy_masked
                      : "Direct (OUTBOUND_HTTP_PROXY vide)"}
                  </div>
                </div>
                <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
                  <div className="text-slate-400">PIN Chef de Service</div>
                  <div className="font-bold text-slate-200 mt-0.5">
                    {opsecQuery.data?.chief_pin_enabled ? "Verrouillé (.env)" : "Mode ouvert LAN"}
                  </div>
                </div>
                <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
                  <div className="text-slate-400">Moteur IA effectif</div>
                  <div className="font-mono font-bold text-cyan-300 mt-0.5">
                    {opsecQuery.data?.effective_ai_provider || "disabled"}
                  </div>
                </div>
                <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
                  <div className="text-slate-400">Certificat HTTPS LAN</div>
                  <div className="font-bold text-slate-200 mt-0.5">
                    {opsecQuery.data?.tls_certs_present ? "certs/server.crt présent" : "HTTP local (générer certs/)"}
                  </div>
                </div>
              </div>

              <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5 text-[10px] text-slate-400">
                <div className="font-semibold text-slate-300 mb-1">Activer HTTPS sur la tour Windows SDAT :</div>
                <code className="font-mono text-cyan-300 block">
                  python scripts/generate_lan_tls.py --ip 192.168.1.50
                </code>
              </div>
            </div>

            {/* Journal d'audit chaîné SHA-256 */}
            <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-xs font-extrabold uppercase tracking-wider text-emerald-300">
                  Journal d&apos;Audit Chaîné SHA-256 (Anti-Altération)
                </h2>
                <button
                  type="button"
                  disabled={verifyChainMut.isPending}
                  onClick={() => verifyChainMut.mutate()}
                  className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-950/35 px-2.5 py-1 text-[11px] font-semibold text-emerald-200 hover:bg-emerald-900/40"
                >
                  <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                  Vérifier la chaîne
                </button>
              </div>

              {opsecQuery.data?.audit_chain && (
                <div
                  className={`rounded-xl border p-3 text-xs space-y-1 ${
                    opsecQuery.data.audit_chain.valid
                      ? "border-emerald-500/40 bg-emerald-950/25 text-emerald-100"
                      : "border-rose-500/50 bg-rose-950/40 text-rose-100"
                  }`}
                >
                  <div className="font-bold">
                    {opsecQuery.data.audit_chain.valid
                      ? `Chaîne cryptographique VALIDE (${opsecQuery.data.audit_chain.verified_entries}/${opsecQuery.data.audit_chain.total_entries} événements)`
                      : `ALTÉRATION DÉTECTÉE à l'entrée #${opsecQuery.data.audit_chain.broken_at_id}`}
                  </div>
                  <div className="font-mono text-[10px] text-slate-300 break-all">
                    Tête de chaîne : {opsecQuery.data.audit_chain.head_hash}
                  </div>
                </div>
              )}

              <div className="max-h-96 overflow-y-auto divide-y divide-slate-800/80 rounded-xl border border-slate-800 bg-slate-950/70">
                {(auditLogsQuery.data || []).map((log) => (
                  <div key={log.id} className="px-3 py-2 text-[11px] space-y-0.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-bold text-slate-200">
                        {log.actor} <span className="text-slate-500">({log.role})</span> ·{" "}
                        <span className="text-cyan-300">{log.action}</span>
                      </span>
                      <span className="text-[10px] text-slate-500">{formatRelativeTime(log.created_at)}</span>
                    </div>
                    {log.detail && <div className="text-slate-400 truncate">{log.detail}</div>}
                    {log.entry_hash && (
                      <div className="font-mono text-[9.5px] text-emerald-400/80">
                        sha256:{log.entry_hash.slice(0, 24)}…
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}
      </div>
    </main>
  );
}
