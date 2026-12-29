import type {
  AiModuleCacheResponse,
  AiStatusResponse,
  AiWindowHours,
  ArchiveRagResponse,
  ArticleContextLinksResponse,
  ArticleDetail,
  ArticlesPageResponse,
  AudioJobItem,
  AudioStreamItem,
  AudioTranscriberStatus,
  AuditChainVerifyResponse,
  AuditLogItem,
  BulletinArchiveItem,
  BulletinArticle,
  BulletinCompareResponse,
  BulletinQualityCheck,
  BulletinTop10Response,
  CaseDetail,
  CaseSummary,
  ClusterComparisonResponse,
  CorrelationResponse,
  CyberAdvisoryListResponse,
  CyberBrandWatchItem,
  CyberIocListResponse,
  CyberSummaryResponse,
  CyberSurfaceAlertsResponse,
  CyberWatchStackItem,
  DeskStats,
  EnrichmentResponse,
  EntityDirectoryItem,
  EntityDossier,
  EntityGraphResponse,
  EntityWatchRuleItem,
  EvidenceSealSummary,
  EvidenceVerifyResponse,
  ExifInspectionReport,
  FolderItem,
  JarvisAnalyzeResponse,
  JarvisBriefing,
  JarvisBriefingSlot,
  JarvisBudgetStatus,
  JarvisConcordanceStatus,
  JarvisCorrelateResponse,
  JarvisOverviewResponse,
  JarvisQueryResponse,
  JarvisSettings,
  JarvisStatusPatchResponse,
  JarvisWindowHours,
  MediaVerificationDetail,
  MediaVerificationSummary,
  MonthlyReportPreview,
  MorningSitrepSettings,
  NotificationChannel,
  OpsecStatusResponse,
  OsintPivotResponse,
  PageMonitorEvent,
  PageMonitorItem,
  PdfInspectionReport,
  PropagationAnalysisResponse,
  RuleItem,
  SanctionEntityMatch,
  SanctionsSearchResponse,
  SavedViewItem,
  SemanticGraphResponse,
  SitrepArchiveItem,
  SitrepData,
  SitrepNarrativesResponse,
  SolarChronoResponse,
  SourceHealthEvent,
  SourceItem,
  SourcesHealthResponse,
  TacticalMapResponse,
  TagItem,
  ThreatFeedsResponse,
  Top10DecideResponse,
  TranslationStatusResponse,
  VideoArchiveItem,
  VideoArchiverStatus,
  VideoProbeResponse,
  VideoVerifyResponse,
  VerifySealResponse,
  WeatherChronoResponse,
  AvatarForensicsResponse,
  ChronobiologyResponse,
  CibCampaignsResponse,
  FacebookEventsResponse,
  FacebookPageDeletionCheckResponse,
  FacebookPageEvent,
  FacebookPageSnapshot,
  FacebookPollResult,
  FacebookPostStatusCheck,
  FacebookPostsFeedResponse,
  FacebookWatchedPage,
  SocialProfileUrlResponse,
  SocmintDorksResponse,
  SocmintInvestigationDetail,
  SocmintInvestigationSummary,
  SocmintVerifyResponse,
  StylometryResponse,
  TelegramScanResponse,
  ThreadAnalyzeResponse,
  UsernameHuntResponse,
} from "../types/api";
import { useDeskStore } from "../stores/useDeskStore";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit & { signal?: AbortSignal; timeoutMs?: number } = {}
): Promise<T> {
  const { timeoutMs = 45_000, signal: externalSignal, ...fetchOpts } = options;
  const isFormData = fetchOpts.body instanceof FormData;
  const { analystName, chiefPinRequired } = useDeskStore.getState();
  const headers: Record<string, string> = {
    Accept: "application/json",
    "X-SDAT-Analyst": encodeURIComponent(analystName || "Admin SDAT"),
    ...(chiefPinRequired ? {} : { "X-SDAT-Role": "chief" }),
    ...(isFormData ? {} : { "Content-Type": "application/json" }),
    ...(fetchOpts.headers as Record<string, string> | undefined),
  };

  const controller = new AbortController();
  let timedOut = false;
  const timer = timeoutMs > 0 ? setTimeout(() => { timedOut = true; controller.abort(); }, timeoutMs) : null;
  const onExternalAbort = () => controller.abort();
  if (externalSignal) {
    if (externalSignal.aborted) controller.abort();
    else externalSignal.addEventListener("abort", onExternalAbort, { once: true });
  }

  let resp: Response;
  try {
    resp = await fetch(path, { credentials: "same-origin", ...fetchOpts, headers, signal: controller.signal });
  } catch (err) {
    if (timedOut) {
      throw new ApiError(408, `Délai dépassé (${Math.round(timeoutMs / 1000)} s) — réessayez ou réduisez le périmètre.`);
    }
    if (controller.signal.aborted) {
      throw new ApiError(499, "Requête annulée par l'opérateur.");
    }
    throw err;
  } finally {
    if (timer) clearTimeout(timer);
    if (externalSignal) externalSignal.removeEventListener("abort", onExternalAbort);
  }
  if (!resp.ok) {
    let detail = `Erreur HTTP ${resp.status}`;
    try {
      const errJson = await resp.json();
      if (errJson?.detail) {
        detail = typeof errJson.detail === "string" ? errJson.detail : JSON.stringify(errJson.detail);
      }
    } catch {
      // ignore non-json error body
    }
    throw new ApiError(resp.status, detail);
  }
  const ct = resp.headers.get("content-type") || "";
  if (ct.includes("application/json")) {
    return (await resp.json()) as T;
  }
  return (await resp.text()) as unknown as T;
}

export function buildQuery(params: Record<string, string | number | boolean | null | undefined>): string {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === null || v === undefined || v === "" || v === false) continue;
    qs.set(k, String(v));
  }
  const s = qs.toString();
  return s ? `?${s}` : "";
}

export const api = {
  // Système
  getStats: (signal?: AbortSignal) => apiFetch<DeskStats>("/api/stats", { signal }),
  triggerSync: () => apiFetch<{ message: string; status: string }>("/api/sync", { method: "POST" }),
  triggerBackup: () => apiFetch<{ message: string; backup_file: string }>("/api/backup", { method: "POST" }),
  retryFailedTranslations: () =>
    apiFetch<{ reset_count: number; message: string }>("/api/admin/translation/retry-failed", { method: "POST" }),

  // Articles
  getArticles: (params: Record<string, string | number | boolean | null | undefined>, signal?: AbortSignal) =>
    apiFetch<ArticlesPageResponse>(`/api/articles${buildQuery(params)}`, { signal }),
  getArticle: (id: number, markRead = false, signal?: AbortSignal) =>
    apiFetch<ArticleDetail>(`/api/articles/${id}?mark_read=${markRead}`, { signal }),
  setArticleRead: (id: number, is_read: boolean) =>
    apiFetch<{ id: number; is_read: boolean }>(`/api/articles/${id}/read`, {
      method: "PATCH",
      body: JSON.stringify({ is_read }),
    }),
  toggleBookmark: (id: number) =>
    apiFetch<{ id: number; is_bookmarked: boolean; workflow_status?: string; message: string }>(
      `/api/articles/${id}/bookmark`,
      { method: "POST" }
    ),
  markAllRead: (params: { keyword_id?: number | null; folder_id?: number | null; source_id?: number | null }) =>
    apiFetch<{ updated_count: number; message: string }>(`/api/articles/mark-all-read${buildQuery(params)}`, {
      method: "POST",
    }),
  translateArticle: (id: number, force = false) =>
    apiFetch<{ id: number; title_fr: string; content_fr: string; status: string }>(
      `/api/articles/${id}/translate?force=${force}`,
      { method: "POST" }
    ),
  translateBatch: (article_ids: number[]) =>
    apiFetch<{
      count: number;
      items: Array<{ id: number; title_fr: string; content_fr: string; status: string }>;
    }>("/api/articles/translate-batch", {
      method: "POST",
      body: JSON.stringify({ article_ids }),
    }),
  extractFulltext: (id: number) =>
    apiFetch<{ id: number; enriched: boolean; content_clean: string; title_fr?: string; content_fr?: string }>(
      `/api/articles/${id}/extract-fulltext`,
      { method: "POST" }
    ),
  updateNote: (id: number, payload: { analyst_note?: string; reliability_score?: string }) =>
    apiFetch<{ id: number; updated: boolean }>(`/api/articles/${id}/note`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  updateBulletinMeta: (id: number, payload: Record<string, unknown>) =>
    apiFetch<{ id: number; updated: boolean }>(`/api/articles/${id}/bulletin-meta`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  checkArticleImageReuse: (id: number) =>
    apiFetch<{
      ok: boolean;
      article_id: number;
      dhash_hex: string;
      sha256: string;
      is_generic_logo: boolean;
      recycled: boolean;
      match?: {
        fingerprint_id: number;
        earliest_article_id?: number | null;
        earliest_title: string;
        earliest_source: string;
        earliest_url?: string;
        earliest_published_at: string;
        distance: number;
        days_apart: number;
      } | null;
    }>(`/api/articles/${id}/check-image-reuse`, { method: "POST" }),
  markFingerprintGeneric: (fingerprintId: number) =>
    apiFetch<{ found: boolean; marked_fingerprints: number; cleared_articles: number }>(
      `/api/media/fingerprints/${fingerprintId}/mark-generic`,
      { method: "POST" }
    ),

  // Théâtres / Dossiers / Tags / Vues
  getFolders: (signal?: AbortSignal) => apiFetch<FolderItem[]>("/api/folders", { signal }),
  createFolder: (payload: { name: string; icon?: string; keywords?: string[]; source_url?: string }) =>
    apiFetch<FolderItem>("/api/folders", { method: "POST", body: JSON.stringify(payload) }),
  deleteFolder: (id: number) => apiFetch<{ message: string }>(`/api/folders/${id}`, { method: "DELETE" }),
  addFolderKeyword: (folderId: number, payload: { term: string; color?: string }) =>
    apiFetch<{ id: number; term: string }>(`/api/folders/${folderId}/keywords`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  removeFolderKeyword: (folderId: number, kwId: number) =>
    apiFetch<{ message: string }>(`/api/folders/${folderId}/keywords/${kwId}`, { method: "DELETE" }),

  getTags: (signal?: AbortSignal) => apiFetch<TagItem[]>("/api/tags", { signal }),
  createTag: (payload: { name: string; color: string }) =>
    apiFetch<TagItem>("/api/tags", { method: "POST", body: JSON.stringify(payload) }),
  deleteTag: (id: number) => apiFetch<{ message: string }>(`/api/tags/${id}`, { method: "DELETE" }),
  addArticleTag: (articleId: number, tag_id: number) =>
    apiFetch(`/api/articles/${articleId}/tags`, { method: "POST", body: JSON.stringify({ tag_id }) }),
  removeArticleTag: (articleId: number, tagId: number) =>
    apiFetch(`/api/articles/${articleId}/tags/${tagId}`, { method: "DELETE" }),

  getSavedViews: (signal?: AbortSignal) => apiFetch<SavedViewItem[]>("/api/saved-views", { signal }),
  createSavedView: (payload: { name: string; icon: string; filters_json: string }) =>
    apiFetch<SavedViewItem>("/api/saved-views", { method: "POST", body: JSON.stringify(payload) }),
  deleteSavedView: (id: number) => apiFetch(`/api/saved-views/${id}`, { method: "DELETE" }),

  // Sources, Web Feeds, Telegram, Catalogue, OPML
  getSources: (signal?: AbortSignal) => apiFetch<SourceItem[]>("/api/sources", { signal }),
  getSourcesHealth: (status?: string, sourceType?: string, signal?: AbortSignal) => {
    const params = {
      status: status && status !== "all" ? status : undefined,
      source_type: sourceType && sourceType !== "all" ? sourceType : undefined,
    };
    return apiFetch<SourcesHealthResponse>(`/api/sources/health${buildQuery(params)}`, { signal });
  },
  recheckFailingSources: () =>
    apiFetch<{ checked: number; recovered: number; still_failing: number; added_total: number }>(
      "/api/sources/health/recheck-failing",
      { method: "POST" }
    ),
  getSourceHealthHistory: (id: number, limit = 30) =>
    apiFetch<SourceHealthEvent[]>(`/api/sources/${id}/health-history?limit=${limit}`),
  resetSourceCircuit: (id: number) =>
    apiFetch<{ source_id: number; added: number; error?: string | null; message: string }>(
      `/api/sources/${id}/reset-circuit`,
      { method: "POST" }
    ),
  discoverFeed: (url: string) =>
    apiFetch<{
      success: boolean;
      site_url: string;
      site_title?: string;
      favicon_url?: string;
      web_feed_available?: boolean;
      message?: string;
      discovered_feeds?: Array<{
        name: string;
        feed_url: string;
        type: string;
        entries_count: number;
        sample_articles: Array<{ title: string; link: string }>;
      }>;
    }>("/api/sources/discover", { method: "POST", body: JSON.stringify({ url }) }),
  previewWebFeed: (url: string, css_selector?: string) =>
    apiFetch<{
      success: boolean;
      url: string;
      site_title?: string;
      count: number;
      error?: string | null;
      items: Array<{ title: string; link: string; summary: string }>;
    }>("/api/sources/web-feed/preview", { method: "POST", body: JSON.stringify({ url, css_selector }) }),
  createSource: (payload: Record<string, unknown>) =>
    apiFetch<{ id: number; message: string }>("/api/sources", { method: "POST", body: JSON.stringify(payload) }),
  toggleSource: (id: number) => apiFetch(`/api/sources/${id}/toggle`, { method: "PATCH" }),
  syncSource: (id: number) => apiFetch<{ message: string }>(`/api/sources/${id}/sync`, { method: "POST" }),
  moveSourceFolder: (id: number, folder_id: number | null) =>
    apiFetch(`/api/sources/${id}/folder`, { method: "PATCH", body: JSON.stringify({ folder_id }) }),
  deleteSource: (id: number, deleteArticles = false, keepStarred = true) =>
    apiFetch<{ message: string; deleted_articles: number }>(
      `/api/sources/${id}?delete_articles=${deleteArticles}&keep_starred=${keepStarred}`,
      { method: "DELETE" }
    ),
  addTelegramChannel: (payload: { handle: string; name?: string; folder_id?: number | null }) =>
    apiFetch<{ id: number; name: string }>("/api/sources/telegram/add", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getCatalog: () =>
    apiFetch<
      Array<{
        name: string;
        category: string;
        region: string;
        color: string;
        feed_url: string;
        site_url: string;
        description: string;
        is_installed: boolean;
      }>
    >("/api/sources/catalog"),
  installCatalog: (feed_urls: string[]) =>
    apiFetch<{ installed_count: number }>("/api/sources/catalog/install", {
      method: "POST",
      body: JSON.stringify({ feed_urls }),
    }),
  importOpml: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return apiFetch<{ imported_count: number; total_found: number; message: string }>("/api/sources/opml-import", {
      method: "POST",
      body: fd,
    });
  },

  // Règles SDAT
  getRules: () => apiFetch<RuleItem[]>("/api/rules"),
  createRule: (payload: { name: string; conditions_json: string; actions_json: string }) =>
    apiFetch<RuleItem>("/api/rules", { method: "POST", body: JSON.stringify(payload) }),
  toggleRule: (id: number) => apiFetch(`/api/rules/${id}/toggle`, { method: "PATCH" }),
  deleteRule: (id: number) => apiFetch(`/api/rules/${id}`, { method: "DELETE" }),

  // Intelligence : SITREP, Clusters, Entités & Fiches Cibles
  getSitrep: (hours = 24, signal?: AbortSignal) => apiFetch<SitrepData>(`/api/sitrep?hours=${hours}`, { signal }),
  rebuildClusters: () =>
    apiFetch<{ clusters_created: number; articles_clustered: number }>("/api/clusters/rebuild", { method: "POST" }),
  getEntitiesDirectory: (days = 14) => apiFetch<EntityDirectoryItem[]>(`/api/entities/directory?days=${days}`),
  getEntityWatchRules: () => apiFetch<EntityWatchRuleItem[]>("/api/entities/watch-rules"),
  upsertEntityWatchRule: (payload: {
    canonical_name: string;
    is_active?: boolean;
    min_mentions_24h?: number;
    min_velocity_ratio?: number;
    min_distinct_sources?: number;
    cooldown_hours?: number;
    channel_ids?: number[];
  }) => apiFetch<{ saved: boolean; rule: Record<string, unknown> }>("/api/entities/watch-rules", { method: "PUT", body: JSON.stringify(payload) }),
  deleteEntityWatchRule: (ruleId: number) => apiFetch<{ message: string }>(`/api/entities/watch-rules/${ruleId}`, { method: "DELETE" }),
  evaluateEntityWatchRules: (dryRun = true) =>
    apiFetch<{
      dry_run: boolean;
      rules_evaluated: number;
      triggered_count: number;
      alerts_sent: number;
      skipped_cooldown: string[];
      triggered: Array<{ canonical_name: string; mentions_24h: number; velocity_ratio: number; distinct_sources: number }>;
    }>(`/api/entities/watch-rules/evaluate?dry_run=${dryRun}`, { method: "POST" }),
  getEntityDossier: (name: string, days = 14) =>
    apiFetch<EntityDossier>(`/api/entities/dossier${buildQuery({ name, days })}`),
  getEntityAliases: () =>
    apiFetch<Array<{ id: number; canonical_name: string; alias: string; category: string; color: string; entity_role: string }>>(
      "/api/entities/aliases"
    ),
  createEntityAlias: (payload: { canonical_name: string; alias: string; category: string; color: string; entity_role?: string }) =>
    apiFetch("/api/entities/aliases", { method: "POST", body: JSON.stringify(payload) }),
  deleteEntityAlias: (id: number) => apiFetch(`/api/entities/aliases/${id}`, { method: "DELETE" }),
  reindexEntities: () => apiFetch<{ reindexed_count: number; message: string }>("/api/entities/reindex", { method: "POST" }),

  // Revue de Presse SDAT V6
  getBulletinStarred: (period = "all", validatedOnly = false) =>
    apiFetch<{
      count: number;
      rubriques: string[];
      draft: { edition: string; period_filter: string; density_mode: string; chief_note: string };
      quality: BulletinQualityCheck;
      items: BulletinArticle[];
    }>(`/api/bulletin/starred${buildQuery({ period, validated_only: validatedOnly })}`),
  saveBulletinDraft: (payload: { edition: string; period_filter: string; density_mode: string; chief_note: string }) =>
    apiFetch("/api/bulletin/draft-meta", { method: "POST", body: JSON.stringify(payload) }),
  reorderBulletin: (ordered_ids: number[]) =>
    apiFetch("/api/bulletin/reorder", { method: "POST", body: JSON.stringify({ ordered_ids }) }),
  prepareAllBulletin: (period = "all") =>
    apiFetch<{ message: string; fulltext_enriched: number; translated: number; media_sanctuarized: number }>(
      `/api/bulletin/prepare-all?period=${period}`,
      { method: "POST" }
    ),
  getMessagingSummary: (edition: string, period: string) =>
    apiFetch<{ summary: string }>(`/api/bulletin/messaging-summary${buildQuery({ edition, period })}`),
  archiveBulletin: (payload: {
    edition: string;
    period_filter: string;
    density_mode: string;
    chief_note: string;
    unstar_after: boolean;
  }) => apiFetch<BulletinArchiveItem>("/api/bulletin/archive", { method: "POST", body: JSON.stringify(payload) }),
  getBulletinArchives: () => apiFetch<BulletinArchiveItem[]>("/api/bulletin/archives"),
  deleteBulletinArchive: (id: number) => apiFetch(`/api/bulletin/archives/${id}`, { method: "DELETE" }),
  compareArchives: (left_id: number, right_id: number) =>
    apiFetch<BulletinCompareResponse>(`/api/bulletin/archives/compare?left_id=${left_id}&right_id=${right_id}`),

  // IA Hybride & Traduction Souveraine
  getAiStatus: () => apiFetch<AiStatusResponse>("/api/ai/status"),
  updateAiSettings: (payload: Record<string, unknown>) =>
    apiFetch<{ updated: boolean; status: AiStatusResponse }>("/api/ai/settings", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  getTranslationStatus: () => apiFetch<TranslationStatusResponse>("/api/translation/status"),
  updateTranslationSettings: (payload: Record<string, unknown>) =>
    apiFetch<{ updated: boolean; status: TranslationStatusResponse }>("/api/translation/settings", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  analyzeArticleAi: (articleId: number) =>
    apiFetch<{
      article_id: number;
      summary_bullets: string[];
      strategic_stakes: string;
      ai_summary: string;
      suggested_rubrique: string;
      suggested_nato_score: string;
      sentiment_score: number;
      emergent_entities: string[];
    }>(`/api/ai/analyze-article/${articleId}`, { method: "POST" }),
  draftChiefNoteAi: (edition: string, period_filter: string) =>
    apiFetch<{ chief_note: string; key_watchpoints: string[] }>("/api/ai/draft-chief-note", {
      method: "POST",
      body: JSON.stringify({ edition, period_filter }),
    }),
  generateSitrepBriefAi: (hours = 24) =>
    apiFetch<{ executive_summary: string; theater_highlights: string[]; weak_signals_assessment: string }>(
      `/api/ai/sitrep-brief?hours=${hours}`,
      { method: "POST" }
    ),

  // Notifications & Diffusion Proactive
  getNotificationChannels: () => apiFetch<NotificationChannel[]>("/api/notifications/channels"),
  createNotificationChannel: (payload: Record<string, unknown>) =>
    apiFetch("/api/notifications/channels", { method: "POST", body: JSON.stringify(payload) }),
  deleteNotificationChannel: (id: number) =>
    apiFetch(`/api/notifications/channels/${id}`, { method: "DELETE" }),
  testNotificationChannel: (id: number) =>
    apiFetch<{ success: boolean; detail: string }>(`/api/notifications/channels/${id}/test`, { method: "POST" }),
  getDigestSettings: () =>
    apiFetch<{ enabled: boolean; hour_eat: number; edition: string; period_filter: string; include_docx: boolean }>(
      "/api/notifications/digest-settings"
    ),
  updateDigestSettings: (payload: Record<string, unknown>) =>
    apiFetch("/api/notifications/digest-settings", { method: "PUT", body: JSON.stringify(payload) }),
  sendDigestNow: (edition: string, period: string) =>
    apiFetch<{ channels_targeted: number; sent: number; errors: string[] }>(
      `/api/notifications/digest/send${buildQuery({ edition, period })}`,
      { method: "POST" }
    ),
  getNotificationLogs: () =>
    apiFetch<
      Array<{
        id: number;
        channel_name?: string;
        channel_type?: string;
        event_type: string;
        status: string;
        error_msg?: string;
        sent_at: string;
      }>
    >("/api/notifications/logs"),

  // === V6.1 SUITE RENSEIGNEMENT SDAT ===
  getGeoMap: (hours = 48, country?: string, urgentOnly = false, signal?: AbortSignal) =>
    apiFetch<TacticalMapResponse>(`/api/geo/map${buildQuery({ hours, country, urgent_only: urgentOnly })}`, { signal }),
  backfillGeo: () => apiFetch<{ updated: number; message: string }>("/api/geo/backfill", { method: "POST" }),

  getCases: (status?: string) => apiFetch<CaseSummary[]>(`/api/cases${buildQuery({ status })}`),
  createCase: (payload: { title: string; theater?: string; priority?: string; summary?: string; lead_analyst?: string }) =>
    apiFetch<CaseDetail>("/api/cases", { method: "POST", body: JSON.stringify(payload) }),
  getCaseDetail: (id: number) => apiFetch<CaseDetail>(`/api/cases/${id}`),
  updateCase: (id: number, payload: Record<string, unknown>) =>
    apiFetch<CaseDetail>(`/api/cases/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteCase: (id: number) => apiFetch<{ message: string }>(`/api/cases/${id}`, { method: "DELETE" }),
  attachArticleToCase: (caseId: number, article_id: number, analyst_comment = "") =>
    apiFetch<{ attached: boolean }>(`/api/cases/${caseId}/articles`, {
      method: "POST",
      body: JSON.stringify({ article_id, analyst_comment }),
    }),
  detachArticleFromCase: (caseId: number, articleId: number) =>
    apiFetch<{ message: string }>(`/api/cases/${caseId}/articles/${articleId}`, { method: "DELETE" }),
  addCaseNote: (caseId: number, content: string) =>
    apiFetch(`/api/cases/${caseId}/notes`, { method: "POST", body: JSON.stringify({ content }) }),
  deleteCaseNote: (caseId: number, noteId: number) =>
    apiFetch(`/api/cases/${caseId}/notes/${noteId}`, { method: "DELETE" }),
  generateCaseAiSummary: (caseId: number) =>
    apiFetch<{ case_id: number; mode: string; summary: string; watchpoints: string[] }>(`/api/cases/${caseId}/ai-summary`, {
      method: "POST",
    }),

  getEntityGraph: (days = 14, minWeight = 1) =>
    apiFetch<EntityGraphResponse>(`/api/intelligence/graph${buildQuery({ days, min_weight: minWeight })}`),
  getPropagationAnalysis: (hours = 72) =>
    apiFetch<PropagationAnalysisResponse>(`/api/intelligence/propagation${buildQuery({ hours })}`),
  queryArchiveRag: (question: string, days = 30) =>
    apiFetch<ArchiveRagResponse>("/api/intelligence/rag", {
      method: "POST",
      body: JSON.stringify({ question, days, max_sources: 8 }),
    }),

  previewYouTubeChannel: (channel: string) =>
    apiFetch<{
      success: boolean;
      channel_id: string;
      channel_name: string;
      feed_url: string;
      count: number;
      items: Array<{ video_id: string; title: string; link: string; published: string; thumbnail: string }>;
      error?: string | null;
    }>("/api/sources/youtube/preview", { method: "POST", body: JSON.stringify({ channel }) }),
  addYouTubeChannel: (payload: { channel: string; name?: string; category?: string; folder_id?: number | null }) =>
    apiFetch<{ id: number; name: string; message: string }>("/api/sources/youtube/add", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getPageMonitors: () => apiFetch<PageMonitorItem[]>("/api/monitors"),
  createPageMonitor: (payload: { name: string; url: string; css_selector?: string; category?: string; monitor_type?: string }) =>
    apiFetch<{ id: number; message: string }>("/api/monitors", { method: "POST", body: JSON.stringify(payload) }),
  checkPageMonitor: (id: number) =>
    apiFetch<{ ok: boolean; changed?: boolean; pdfs_found?: number; ingested_articles?: number; diff_summary?: string; error?: string }>(
      `/api/monitors/${id}/check`,
      { method: "POST" }
    ),
  getPageMonitorEvents: (id: number) => apiFetch<PageMonitorEvent[]>(`/api/monitors/${id}/events`),
  togglePageMonitor: (id: number) => apiFetch<{ id: number; is_active: boolean }>(`/api/monitors/${id}/toggle`, { method: "PATCH" }),
  deletePageMonitor: (id: number) => apiFetch<{ message: string }>(`/api/monitors/${id}`, { method: "DELETE" }),

  // === V6.3 SITREP MATINAL 07H EAT & RAPPORTS MENSUELS WORD/EXCEL ===
  getMorningSitrepSettings: () => apiFetch<MorningSitrepSettings>("/api/sitrep/morning/settings"),
  updateMorningSitrepSettings: (payload: MorningSitrepSettings) =>
    apiFetch<{ updated: boolean; settings: MorningSitrepSettings }>("/api/sitrep/morning/settings", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  generateMorningSitrepNow: (periodHours = 24, dispatch = true) =>
    apiFetch<{
      skipped: boolean;
      id: number;
      ref_code: string;
      sitrep_date_eat: string;
      sent_channels_count: number;
      errors?: string[];
    }>(`/api/sitrep/morning/generate-now${buildQuery({ force: true, dispatch, period_hours: periodHours })}`, {
      method: "POST",
    }),
  getMorningSitrepArchives: (limit = 30) =>
    apiFetch<SitrepArchiveItem[]>(`/api/sitrep/morning/archives?limit=${limit}`),
  getMonthlyReportPreview: (month?: string) =>
    apiFetch<MonthlyReportPreview>(`/api/reports/monthly/preview${buildQuery({ month })}`),

  getWhoami: () =>
    apiFetch<{
      actor: string;
      role: "analyst" | "chief";
      is_chief: boolean;
      chief_pin_required: boolean;
      via_tailscale: boolean;
    }>("/api/actor/whoami"),
  unlockChiefMode: (pin: string, actor_name?: string) =>
    apiFetch<{ unlocked: boolean; role: "chief"; actor: string; session_hours: number }>("/api/actor/chief-unlock", {
      method: "POST",
      body: JSON.stringify({ pin, actor_name }),
    }),
  lockChiefMode: () =>
    apiFetch<{ unlocked: boolean; role: "analyst"; actor: string }>("/api/actor/chief-lock", {
      method: "POST",
    }),
  updateArticleWorkflow: (articleId: number, workflow_status: "raw" | "proposed" | "validated" | "rejected", comment = "") =>
    apiFetch<{ id: number; workflow_status: string; actor: string }>(`/api/articles/${articleId}/workflow`, {
      method: "PATCH",
      body: JSON.stringify({ workflow_status, also_bookmark: true, comment }),
    }),
  updateSourceReliability: (sourceId: number, reliability_grade: string) =>
    apiFetch<{ id: number; reliability_grade: string }>(`/api/sources/${sourceId}/reliability`, {
      method: "PATCH",
      body: JSON.stringify({ reliability_grade }),
    }),
  getAuditLogs: (limit = 80) => apiFetch<AuditLogItem[]>(`/api/audit-logs?limit=${limit}`),

  // === V6.4 TRANSCRIPTION AUDIO / RADIO / TV (WHISPER CPU) ===
  getAudioStatus: () => apiFetch<AudioTranscriberStatus>("/api/audio/status"),
  uploadAudioFile: (formData: FormData) =>
    apiFetch<{
      job_id: number;
      status: string;
      article_id: number;
      language: string;
      quality_warning: string;
      duration_sec: number;
      transcript_preview: string;
    }>("/api/audio/upload", { method: "POST", body: formData }),
  getAudioJobs: (limit = 30) => apiFetch<AudioJobItem[]>(`/api/audio/jobs?limit=${limit}`),
  getAudioStreams: () => apiFetch<AudioStreamItem[]>("/api/audio/streams"),
  createAudioStream: (payload: {
    name: string;
    stream_url: string;
    language: string;
    category?: string;
    duration_sec?: number;
  }) =>
    apiFetch<{ id: number; name: string; stream_url: string; language: string }>("/api/audio/streams", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteAudioStream: (id: number) =>
    apiFetch<{ message: string }>(`/api/audio/streams/${id}`, { method: "DELETE" }),
  captureAudioStream: (id: number) =>
    apiFetch<{
      job_id: number;
      status: string;
      article_id: number;
      language: string;
      quality_warning: string;
      duration_sec: number;
      transcript_preview: string;
    }>(`/api/audio/streams/${id}/capture`, { method: "POST" }),
  transcribeYoutubeArticle: (articleId: number, language = "fr") =>
    apiFetch<{
      article_id: number;
      status?: string;
      already_captioned?: boolean;
      message?: string;
      language?: string;
      quality_warning?: string;
      duration_sec?: number;
    }>(`/api/articles/${articleId}/transcribe-youtube?language=${encodeURIComponent(language)}`, {
      method: "POST",
    }),

  // === V7.0 PACK CYBER SDAT (OPSEC, CTI IOC, RADAR CVE/CERT-FR, SURFACE .DJ, FORENSIQUE & PREUVES SHA-256) ===
  getOpsecStatus: () => apiFetch<OpsecStatusResponse>("/api/security/opsec-status"),
  updateOpsecSettings: (payload: { sovereign_strict_mode?: boolean; media_proxy_enabled?: boolean }) =>
    apiFetch<OpsecStatusResponse>("/api/security/opsec-settings", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  verifyAuditChain: () => apiFetch<AuditChainVerifyResponse>("/api/audit-logs/verify"),

  getCyberSummary: () => apiFetch<CyberSummaryResponse>("/api/cyber/summary"),
  getCyberIocs: (params: { ioc_type?: string; q?: string; article_id?: number; limit?: number } = {}) =>
    apiFetch<CyberIocListResponse>(`/api/cyber/iocs${buildQuery(params)}`),
  backfillCyberIocs: (limit = 500) =>
    apiFetch<{ scanned_articles: number; new_iocs_inserted: number; total_iocs: number; by_type: Record<string, number> }>(`/api/cyber/iocs/backfill${buildQuery({ limit })}`, {
      method: "POST",
    }),

  getCyberAdvisories: (params: { source?: string; matched_only?: boolean; kev_only?: boolean; q?: string; limit?: number } = {}) =>
    apiFetch<CyberAdvisoryListResponse>(`/api/cyber/advisories${buildQuery(params)}`),
  syncCyberAdvisories: () =>
    apiFetch<{ fetched: number; inserted: number; matched_stack_count: number; errors: string[]; synced_at: string }>("/api/cyber/advisories/sync", {
      method: "POST",
    }),

  getCyberWatchStack: () => apiFetch<CyberWatchStackItem[]>("/api/cyber/watch-stack"),
  addCyberWatchStack: (payload: { name: string; vendor: string; category: string; keywords: string[] }) =>
    apiFetch<CyberWatchStackItem>("/api/cyber/watch-stack", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteCyberWatchStack: (itemId: number) =>
    apiFetch<{ deleted: boolean; id: number }>(`/api/cyber/watch-stack/${itemId}`, { method: "DELETE" }),

  getCyberBrands: () => apiFetch<CyberBrandWatchItem[]>("/api/cyber/brands"),
  addCyberBrand: (payload: { name: string; keyword: string; official_domains: string[]; category: string }) =>
    apiFetch<CyberBrandWatchItem>("/api/cyber/brands", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteCyberBrand: (brandId: number) =>
    apiFetch<{ deleted: boolean; id: number }>(`/api/cyber/brands/${brandId}`, { method: "DELETE" }),

  getCyberSurfaceAlerts: (params: { status?: string; alert_type?: string; limit?: number } = {}) =>
    apiFetch<CyberSurfaceAlertsResponse>(`/api/cyber/surface-alerts${buildQuery(params)}`),
  scanCyberSurfaceAlerts: (runCrtSh = true) =>
    apiFetch<{ brands_scanned: number; crt_alerts_inserted: number; threat_claims_inserted: number; errors: string[]; scanned_at: string }>(`/api/cyber/surface-alerts/scan${buildQuery({ run_crt_sh: runCrtSh })}`, {
      method: "POST",
    }),
  updateCyberSurfaceAlertStatus: (alertId: number, status: "open" | "confirmed" | "false_positive" | "dismissed") =>
    apiFetch<{ id: number; status: string }>(`/api/cyber/surface-alerts/${alertId}`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    }),

  inspectArticleExif: (articleId: number) =>
    apiFetch<ExifInspectionReport>(`/api/articles/${articleId}/forensics-exif`, { method: "POST" }),
  inspectUploadedFile: (formData: FormData) =>
    apiFetch<ExifInspectionReport | PdfInspectionReport>("/api/cyber/forensics/inspect-file", {
      method: "POST",
      body: formData,
    }),

  sealArticleEvidence: (articleId: number, payload: { case_id?: number | null; note?: string } = {}) =>
    apiFetch<EvidenceSealSummary>(`/api/articles/${articleId}/seal-evidence`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listEvidenceSeals: (caseId?: number) =>
    apiFetch<EvidenceSealSummary[]>(`/api/evidence${buildQuery({ case_id: caseId })}`),
  verifyEvidenceSeal: (sealId: number) =>
    apiFetch<EvidenceVerifyResponse>(`/api/evidence/${sealId}/verify`, { method: "POST" }),

  // === V8.0 SUITE OSINT XXL & CAPTURE VIDÉO PROBATOIRE ===
  getVideosStatus: () => apiFetch<VideoArchiverStatus>("/api/videos/status"),
  probeVideoUrl: (url: string) =>
    apiFetch<VideoProbeResponse>("/api/videos/probe", { method: "POST", body: JSON.stringify({ url }) }),
  startVideoDownload: (payload: { url: string; quality_mode: string; case_id?: number | null }) =>
    apiFetch<{ id: number; seal_code: string; status: string }>("/api/videos/download", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listVideoArchives: (caseId?: number) =>
    apiFetch<VideoArchiveItem[]>(`/api/videos${buildQuery({ case_id: caseId })}`),
  verifyVideoArchive: (archiveId: number) =>
    apiFetch<VideoVerifyResponse>(`/api/videos/${archiveId}/verify`, { method: "POST" }),
  deleteVideoArchive: (archiveId: number) =>
    apiFetch<{ deleted: boolean; id: number }>(`/api/videos/${archiveId}`, { method: "DELETE" }),

  enrichIndicator: (payload: { ioc_type?: string; value: string; force?: boolean }) =>
    apiFetch<EnrichmentResponse>("/api/cyber/enrich", {
      method: "POST",
      body: JSON.stringify({ ioc_type: payload.ioc_type || "auto", value: payload.value, force: Boolean(payload.force) }),
    }),
  getThreatFeeds: (params: { feed_source?: string; regional_only?: boolean; limit?: number } = {}) =>
    apiFetch<ThreatFeedsResponse>(`/api/cyber/threat-feeds${buildQuery(params)}`),
  syncThreatFeeds: () =>
    apiFetch<{ ransomware_inserted: number; urlhaus_inserted: number; regional_hits: number; errors: string[]; synced_at: string }>("/api/cyber/threat-feeds/sync", { method: "POST" }),
  getCyberCorrelation: (limit = 40) =>
    apiFetch<CorrelationResponse>(`/api/cyber/correlation${buildQuery({ limit })}`),

  searchSanctions: (params: { q?: string; program?: string; limit?: number } = {}) =>
    apiFetch<SanctionsSearchResponse>(`/api/sanctions${buildQuery(params)}`),
  syncSanctions: () =>
    apiFetch<{ synced: number; total_in_db: number; source: string; synced_at: string }>("/api/sanctions/sync", { method: "POST" }),
  screenSdatEntitiesSanctions: () =>
    apiFetch<{ matches: SanctionEntityMatch[]; count: number }>("/api/sanctions/screen-entities"),
  runOsintPivot: (payload: { query: string; kind?: string; check_wayback?: boolean }) =>
    apiFetch<OsintPivotResponse>("/api/osint/pivot", {
      method: "POST",
      body: JSON.stringify({ query: payload.query, kind: payload.kind || "auto", check_wayback: payload.check_wayback ?? true }),
    }),
  computeSolarChrono: (payload: { lat: number; lon: number; datetime_iso: string }) =>
    apiFetch<SolarChronoResponse>("/api/cyber/forensics/solar", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // === V8.1 / V8.2 POSTE AUTONOME DE VÉRIFICATION MÉDIA & LABO FORENSIQUE SDAT ===
  verifyMediaUrl: (url: string, autoReverseSearch = true) =>
    apiFetch<MediaVerificationDetail>("/api/verify/analyze-url", {
      method: "POST",
      body: JSON.stringify({ url, auto_reverse_search: autoReverseSearch }),
    }),
  verifyMediaFile: (formData: FormData) =>
    apiFetch<MediaVerificationDetail>("/api/verify/analyze-file", {
      method: "POST",
      body: formData,
    }),
  getVerifyHistory: (limit = 40) =>
    apiFetch<MediaVerificationSummary[]>(`/api/verify/history${buildQuery({ limit })}`),
  getVerifyDetail: (verifyId: number) =>
    apiFetch<MediaVerificationDetail>(`/api/verify/${verifyId}`),
  runVerifyReverseSearch: (verifyId: number, keyframeIndex = 0) =>
    apiFetch<MediaVerificationDetail>(`/api/verify/${verifyId}/reverse-search`, {
      method: "POST",
      body: JSON.stringify({ keyframe_index: keyframeIndex }),
    }),
  runVerifyReverseSearchRoi: (
    verifyId: number,
    payload: { keyframe_index: number; x: number; y: number; w: number; h: number; label?: string }
  ) =>
    apiFetch<MediaVerificationDetail>(`/api/verify/${verifyId}/reverse-search-roi`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  runVerifyScanTopFrames: (verifyId: number) =>
    apiFetch<MediaVerificationDetail>(`/api/verify/${verifyId}/scan-top-frames`, {
      method: "POST",
    }),
  runVerifyOcr: (verifyId: number, payload: { keyframe_index?: number; all_keyframes?: boolean }) =>
    apiFetch<MediaVerificationDetail>(`/api/verify/${verifyId}/ocr`, {
      method: "POST",
      body: JSON.stringify({ keyframe_index: payload.keyframe_index ?? 0, all_keyframes: Boolean(payload.all_keyframes) }),
    }),
  runVerifyTranscribe: (verifyId: number, language = "fr") =>
    apiFetch<MediaVerificationDetail>(`/api/verify/${verifyId}/transcribe`, {
      method: "POST",
      body: JSON.stringify({ language }),
    }),
  runVerifyWeatherChrono: (payload: {
    city_query?: string;
    lat?: number;
    lon?: number;
    date: string;
    hour_local?: number;
    tz_offset_hours?: number;
    verify_id?: number;
  }) =>
    apiFetch<WeatherChronoResponse>("/api/verify/weather-chrono", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  attachVerificationToCase: (verifyId: number, caseId: number, note = "") =>
    apiFetch<MediaVerificationDetail>(`/api/verify/${verifyId}/attach-case`, {
      method: "POST",
      body: JSON.stringify({ case_id: caseId, note }),
    }),
  sealVerificationEvidence: (verifyId: number, caseId?: number, note = "") =>
    apiFetch<VerifySealResponse>(`/api/verify/${verifyId}/seal-evidence`, {
      method: "POST",
      body: JSON.stringify({ case_id: caseId ?? null, note }),
    }),
  archiveVerificationWayback: (verifyId: number) =>
    apiFetch<MediaVerificationDetail>(`/api/verify/${verifyId}/archive-wayback`, {
      method: "POST",
    }),
  deleteVerification: (verifyId: number) =>
    apiFetch<{ deleted: boolean; id: number }>(`/api/verify/${verifyId}`, { method: "DELETE" }),

  // === V9.3 CENTRE SOCMINT & ANTI-AVATAR (SOCKPUPPET UNMASKER) ===
  runSocmintUsernameHunt: (
    payload: { username: string; include_mutations?: boolean; save_investigation?: boolean },
    signal?: AbortSignal
  ) =>
    apiFetch<UsernameHuntResponse>("/api/socmint/username-hunt", {
      method: "POST",
      body: JSON.stringify(payload),
      signal,
      timeoutMs: 90_000,
    }),
  analyzeSocmintAvatarUrl: (avatar_url: string, target_handle = "Avatar suspect") =>
    apiFetch<AvatarForensicsResponse>("/api/socmint/avatar-analyze-url", {
      method: "POST",
      body: JSON.stringify({ avatar_url, target_handle }),
    }),
  analyzeSocmintAvatarFile: (formData: FormData) =>
    apiFetch<AvatarForensicsResponse>("/api/socmint/avatar-analyze-file", {
      method: "POST",
      body: formData,
    }),
  scanSocmintTelegram: (channel: string, claimed_tz_offset = 3, max_pages = 5) =>
    apiFetch<TelegramScanResponse>("/api/socmint/telegram-scan", {
      method: "POST",
      body: JSON.stringify({ channel, claimed_tz_offset, max_pages }),
      timeoutMs: 60_000,
    }),
  profileSocmintUrl: (url: string) =>
    apiFetch<SocialProfileUrlResponse>("/api/socmint/profile-url", {
      method: "POST",
      body: JSON.stringify({ url }),
      timeoutMs: 45_000,
    }),
  analyzeSocmintThread: (raw_text: string, platform = "facebook", save_investigation = true, input_tz_offset = 3) =>
    apiFetch<ThreadAnalyzeResponse>("/api/socmint/thread-analyze", {
      method: "POST",
      body: JSON.stringify({ raw_text, platform, save_investigation, input_tz_offset }),
    }),
  runSocmintStylometry: (payload: {
    unknown_label: string;
    unknown_text: string;
    candidates: Array<{ name: string; text: string }>;
    save_investigation?: boolean;
  }) =>
    apiFetch<StylometryResponse>("/api/socmint/stylometry", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  runSocmintChronobiology: (payload: {
    label_a: string;
    timestamps_a: string;
    claimed_tz_offset?: number;
    input_tz_offset?: number;
    label_b?: string;
    timestamps_b?: string;
    save_investigation?: boolean;
  }) =>
    apiFetch<ChronobiologyResponse>("/api/socmint/chronobiology", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getSocmintCibCampaigns: (hours = 72, window_minutes = 35) =>
    apiFetch<CibCampaignsResponse>(`/api/socmint/cib-campaigns${buildQuery({ hours, window_minutes })}`),
  buildSocmintDorks: (payload: { query: string; city?: string; date_from?: string; date_to?: string }) =>
    apiFetch<SocmintDorksResponse>("/api/socmint/dorks", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getSocmintHistory: (limit = 40) =>
    apiFetch<SocmintInvestigationSummary[]>(`/api/socmint/history${buildQuery({ limit })}`),
  getSocmintDetail: (invId: number) =>
    apiFetch<SocmintInvestigationDetail>(`/api/socmint/${invId}`),
  verifySocmintInvestigation: (invId: number) =>
    apiFetch<SocmintVerifyResponse>(`/api/socmint/${invId}/verify`),
  attachSocmintToCase: (invId: number, case_id: number, note = "") =>
    apiFetch<SocmintInvestigationDetail>(`/api/socmint/${invId}/attach-case`, {
      method: "POST",
      body: JSON.stringify({ case_id, note }),
    }),
  detachSocmintFromCase: (invId: number) =>
    apiFetch<SocmintInvestigationDetail>(`/api/socmint/${invId}/attach-case`, {
      method: "DELETE",
    }),
  deleteSocmintInvestigation: (invId: number) =>
    apiFetch<{ deleted: boolean; id: number }>(`/api/socmint/${invId}`, { method: "DELETE" }),

  // === V9.4 SUIVI PAGES PUBLIQUES FACEBOOK (SOCMINT CONTINU) ===
  listSocmintFacebookPages: () =>
    apiFetch<FacebookWatchedPage[]>("/api/socmint/facebook-pages"),
  addSocmintFacebookPage: (payload: {
    page_input: string;
    category?: string;
    rss_url?: string;
    sync_to_desk?: boolean;
  }) =>
    apiFetch<FacebookPollResult>("/api/socmint/facebook-pages", {
      method: "POST",
      body: JSON.stringify(payload),
      timeoutMs: 45_000,
    }),
  pollSocmintFacebookPage: (pageId: number) =>
    apiFetch<FacebookPollResult>(`/api/socmint/facebook-pages/${pageId}/poll`, {
      method: "POST",
      timeoutMs: 45_000,
    }),
  pollAllSocmintFacebookPages: () =>
    apiFetch<{ polled: number; new_posts: number; drift_events?: number; skipped_sovereign: boolean }>(
      "/api/socmint/facebook-pages/poll-all",
      {
        method: "POST",
        timeoutMs: 90_000,
      }
    ),
  updateSocmintFacebookPage: (
    pageId: number,
    payload: { is_active?: boolean; sync_to_desk?: boolean; rss_url?: string; category?: string }
  ) =>
    apiFetch<FacebookWatchedPage>(`/api/socmint/facebook-pages/${pageId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteSocmintFacebookPage: (pageId: number) =>
    apiFetch<{ deleted: boolean; id: number }>(`/api/socmint/facebook-pages/${pageId}`, {
      method: "DELETE",
    }),
  listSocmintFacebookPosts: (
    params: {
      page_id?: number | null;
      q?: string;
      deleted_only?: boolean;
      edited_only?: boolean;
      limit?: number;
    } = {}
  ) => apiFetch<FacebookPostsFeedResponse>(`/api/socmint/facebook-posts${buildQuery(params)}`),
  checkSocmintFacebookPostStatus: (postId: number) =>
    apiFetch<FacebookPostStatusCheck>(`/api/socmint/facebook-posts/${postId}/check-status`, {
      method: "POST",
      timeoutMs: 30_000,
    }),
  checkSocmintFacebookPageDeletions: (pageId: number, limit = 5) =>
    apiFetch<FacebookPageDeletionCheckResponse>(
      `/api/socmint/facebook-pages/${pageId}/check-deletions${buildQuery({ limit })}`,
      {
        method: "POST",
        timeoutMs: 60_000,
      }
    ),
  listSocmintFacebookSnapshots: (pageId: number, limit = 40) =>
    apiFetch<FacebookPageSnapshot[]>(
      `/api/socmint/facebook-pages/${pageId}/snapshots${buildQuery({ limit })}`
    ),
  listSocmintFacebookEvents: (
    params: {
      page_id?: number | null;
      event_type?: string;
      unacknowledged_only?: boolean;
      limit?: number;
    } = {}
  ) => apiFetch<FacebookEventsResponse>(`/api/socmint/facebook-events${buildQuery(params)}`),
  ackSocmintFacebookEvent: (eventId: number) =>
    apiFetch<FacebookPageEvent>(`/api/socmint/facebook-events/${eventId}/ack`, {
      method: "POST",
    }),
  ackAllSocmintFacebookEvents: (pageId?: number | null) =>
    apiFetch<{ acknowledged: number }>(
      `/api/socmint/facebook-events/ack-all${buildQuery({ page_id: pageId })}`,
      { method: "POST" }
    ),
  analyzeSocmintFacebookVaultAvatar: (sha256: string, label = "Avatar Facebook sanctuarisé") =>
    apiFetch<AvatarForensicsResponse>(
      `/api/socmint/facebook-media/${encodeURIComponent(sha256)}/analyze-avatar${buildQuery({ label })}`,
      { method: "POST", timeoutMs: 45_000 }
    ),

  // === V9.5 MODULES D'ANALYSE IA À LA DEMANDE (R1-R5 + CACHE PASSIF) ===
  getAiModuleCache: <T = unknown>(moduleName: string, cacheKey: string) =>
    apiFetch<AiModuleCacheResponse<T>>(
      `/api/ai/modules/cache${buildQuery({ module_name: moduleName, cache_key: cacheKey })}`
    ),
  analyzeSitrepNarratives: (hours: AiWindowHours, forceRefresh = false) =>
    apiFetch<SitrepNarrativesResponse>("/api/ai/sitrep-narratives", {
      method: "POST",
      body: JSON.stringify({ hours, force_refresh: forceRefresh }),
      timeoutMs: 150_000,
    }),
  getArticleContextLinks: (articleId: number, forceRefresh = false) =>
    apiFetch<ArticleContextLinksResponse>(`/api/ai/articles/${articleId}/context-links`, {
      method: "POST",
      body: JSON.stringify({ force_refresh: forceRefresh }),
      timeoutMs: 150_000,
    }),
  compareClusterSources: (params: { clusterKey?: string; articleId?: number; forceRefresh?: boolean }) =>
    apiFetch<ClusterComparisonResponse>("/api/ai/clusters/compare", {
      method: "POST",
      body: JSON.stringify({
        cluster_key: params.clusterKey ?? null,
        article_id: params.articleId ?? null,
        force_refresh: Boolean(params.forceRefresh),
      }),
      timeoutMs: 150_000,
    }),
  suggestBulletinTop10: (hours: AiWindowHours, edition: string, forceRefresh = false) =>
    apiFetch<BulletinTop10Response>("/api/ai/bulletin-top10", {
      method: "POST",
      body: JSON.stringify({ hours, edition, force_refresh: forceRefresh }),
      timeoutMs: 150_000,
    }),
  decideBulletinTop10: (
    articleId: number,
    payload: { decision: "accept" | "reject"; rubrique?: string; cache_key?: string }
  ) =>
    apiFetch<Top10DecideResponse>(`/api/ai/bulletin-top10/${articleId}/decide`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  extractSemanticEntityGraph: (hours: AiWindowHours, forceRefresh = false) =>
    apiFetch<SemanticGraphResponse>("/api/ai/entities/semantic-graph", {
      method: "POST",
      body: JSON.stringify({ hours, force_refresh: forceRefresh }),
      timeoutMs: 150_000,
    }),

  // === V9.5 COPILOTE OPÉRATIONNEL PROACTIF « MODE JARVIS » (SDAT DJIBOUTI) ===
  getJarvisOverview: (
    params: { hours?: number; zone?: string; min_score?: number } = {},
    signal?: AbortSignal
  ) => {
    const queryParams = {
      hours: params.hours ?? 24,
      zone: params.zone ?? "all",
      min_score: params.min_score ?? 0,
    };
    return apiFetch<JarvisOverviewResponse>(`/api/jarvis/overview${buildQuery(queryParams)}`, { signal });
  },
  correlateJarvis: (hours: JarvisWindowHours = 24, allowAutoLlm = true) =>
    apiFetch<JarvisCorrelateResponse>("/api/jarvis/correlate", {
      method: "POST",
      body: JSON.stringify({ hours, allow_auto_llm: allowAutoLlm }),
      timeoutMs: 120_000,
    }),
  analyzeJarvisConcordance: (concordanceKey: string, forceRefresh = false) =>
    apiFetch<JarvisAnalyzeResponse>(
      `/api/jarvis/concordances/${encodeURIComponent(concordanceKey)}/analyze`,
      {
        method: "POST",
        body: JSON.stringify({ force_refresh: forceRefresh }),
        timeoutMs: 120_000,
      }
    ),
  updateJarvisConcordanceStatus: (concordanceKey: string, status: JarvisConcordanceStatus) =>
    apiFetch<JarvisStatusPatchResponse>(
      `/api/jarvis/concordances/${encodeURIComponent(concordanceKey)}/status`,
      {
        method: "PATCH",
        body: JSON.stringify({ status }),
      }
    ),
  generateJarvisBriefing: (
    slot: JarvisBriefingSlot = "manual",
    hours: 6 | 12 | 24 = 12,
    forceRefresh = false
  ) =>
    apiFetch<JarvisBriefing>("/api/jarvis/briefings/generate", {
      method: "POST",
      body: JSON.stringify({ slot, hours, force_refresh: forceRefresh }),
      timeoutMs: 120_000,
    }),
  queryJarvis: (payload: {
    question: string;
    zone_id?: string | null;
    hours?: JarvisWindowHours;
    force_refresh?: boolean;
  }) =>
    apiFetch<JarvisQueryResponse>("/api/jarvis/query", {
      method: "POST",
      body: JSON.stringify({
        question: payload.question,
        zone_id: payload.zone_id ?? null,
        hours: payload.hours ?? 24,
        force_refresh: Boolean(payload.force_refresh),
      }),
      timeoutMs: 120_000,
    }),
  getJarvisBudget: () => apiFetch<JarvisBudgetStatus>("/api/jarvis/budget"),
  updateJarvisSettings: (payload: Partial<JarvisSettings>) =>
    apiFetch<JarvisSettings>("/api/jarvis/settings", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
};
