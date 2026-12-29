export interface TagItem {
  id: number;
  name: string;
  color: string;
  articles_count?: number;
  matched_term?: string | null;
}

export interface DetectedEntity {
  name: string;
  matched_alias?: string;
  category: string;
  color: string;
}

export interface GeoMention {
  name: string;
  lat: number;
  lon: number;
  country: string;
  geo_type: string;
  color: string;
  count?: number;
}

export interface ArticleSummary {
  id: number;
  guid_hash: string;
  title: string;
  title_fr?: string | null;
  url: string;
  source_name: string;
  source_favicon?: string | null;
  published_at: string;
  summary?: string | null;
  content_clean?: string | null;
  content_fr?: string | null;
  image_url?: string | null;
  local_image_path?: string | null;
  reading_time_min: number;
  keyword_id?: number | null;
  keyword_term?: string | null;
  source_id?: number | null;
  is_read: boolean;
  is_bookmarked: boolean;
  is_sanctuarized: boolean;
  engine: string;
  translation_status?: string | null;
  sdat_rubrique?: string | null;
  analyst_note?: string | null;
  reliability_score: string;
  ai_summary?: string | null;
  ai_cluster_id?: string | null;
  ai_rubrique_suggested?: string | null;
  ai_nato_suggested?: string | null;
  cluster_sources_count?: number | null;
  cluster_articles_count?: number | null;
  cluster_is_weak_signal?: number | null;
  corroboration_count: number;
  tags: TagItem[];
  entities: DetectedEntity[];
  geo_mentions?: GeoMention[];
  workflow_status?: "raw" | "proposed" | "validated" | "rejected";
  proposed_by?: string;
  validated_by?: string;
  nato_rated_by?: string;
  source_reliability_grade?: string;
  image_recycled_flag?: boolean;
  ioc_count?: number;
}

export interface RecycledImageMatch {
  fingerprint_id: number;
  earliest_article_id?: number | null;
  earliest_title: string;
  earliest_source: string;
  earliest_url?: string;
  earliest_published_at: string;
  distance: number;
  days_apart: number;
}

export interface ArticleDetail extends ArticleSummary {
  original_resolved_url?: string | null;
  bulletin_title_override?: string | null;
  bulletin_summary_override?: string | null;
  image_recycled_match?: RecycledImageMatch | null;
  cases?: Array<{ id: number; code_ref: string; title: string }>;
  iocs?: CyberIocItem[];
  exif_metadata?: ExifInspectionReport | null;
  evidence_seals?: EvidenceSealSummary[];
  corroborated_articles: Array<{
    id: number;
    title: string;
    url: string;
    source_name: string;
    published_at: string;
    engine: string;
    reliability_score: string;
  }>;
}

export interface ArticlesPageResponse {
  total: number;
  page: number;
  limit: number;
  pages_count: number;
  items: ArticleSummary[];
}

export interface DeskStats {
  articles_15m: number;
  articles_1h: number;
  articles_8h: number;
  articles_24h: number;
  articles_48h: number;
  articles_7d: number;
  articles_30d: number;
  articles_total: number;
  unread_count: number;
  bookmarked_count: number;
  keywords_active: number;
  sources_active: number;
  sources_total: number;
  sources_failing_count?: number;
  sources_auto_healed_count?: number;
  last_sync: string | null;
  by_engine: Record<string, number>;
  translation?: {
    provider: string;
    disable_mymemory: boolean;
    allow_unofficial_fallback: boolean;
    circuit_breaker_open: boolean;
    completed: number;
    failed: number;
    french_native: number;
    pending: number;
    success_rate_pct: number;
  };
}

export interface FolderSource {
  id: number;
  name: string;
  feed_url: string;
  site_url?: string | null;
  favicon_url?: string | null;
  color: string;
  is_active: boolean;
  source_type: string;
  consecutive_errors: number;
  unread_count: number;
  count_24h: number;
}

export interface FolderKeyword {
  id: number;
  term: string;
  color: string;
  language: string;
  is_active: boolean;
}

export interface FolderItem {
  id: number;
  name: string;
  icon: string;
  position: number;
  articles_count: number;
  unread_count: number;
  count_24h: number;
  count_48h: number;
  sources: FolderSource[];
  keywords: FolderKeyword[];
}

export interface SavedViewItem {
  id: number;
  name: string;
  icon: string;
  filters_json: string;
  position: number;
}

export interface SourceItem {
  id: number;
  name: string;
  feed_url: string;
  site_url?: string | null;
  favicon_url?: string | null;
  category: string;
  color: string;
  is_active: boolean;
  last_polled_at?: string | null;
  last_error?: string | null;
  consecutive_errors: number;
  source_type: "presse_indep" | "officiel" | "osint_terrain" | "web_feed" | "youtube";
  css_selector?: string | null;
  poll_interval_min: number;
  reliability_grade?: string;
  health_status?: string;
  effective_health_status?: string;
  last_http_status?: number | null;
  last_success_at?: string | null;
  last_article_at?: string | null;
  last_latency_ms?: number | null;
  auto_healed_at?: string | null;
  auto_heal_count?: number;
  auto_heal_reason?: string | null;
  articles_count: number;
  articles_24h: number;
  folder_id?: number | null;
}

export interface SourceHealthEvent {
  id: number;
  source_id: number;
  status: string;
  http_status?: number | null;
  latency_ms?: number | null;
  articles_added: number;
  detail: string;
  created_at: string;
}

export interface SourcesHealthResponse {
  kpis: {
    total: number;
    healthy: number;
    auto_healed: number;
    degraded: number;
    silent: number;
    blocked: number;
    circuit_open: number;
    disabled: number;
    unknown: number;
    failing_count: number;
  };
  sources: SourceItem[];
  failing_monitors: Array<{
    id: number;
    name: string;
    url: string;
    category: string;
    last_checked_at?: string | null;
    last_error?: string | null;
  }>;
}

export interface RuleItem {
  id: number;
  name: string;
  is_active: boolean;
  conditions_json: string;
  actions_json: string;
  hit_count: number;
}

export interface ClusterItem {
  cluster_key: string;
  title: string;
  theater: string;
  summary_ai?: string;
  article_count: number;
  sources_count: number;
  velocity_score: number;
  is_weak_signal: number;
  first_seen_at: string;
  last_seen_at: string;
  sources: string[];
  articles: Array<{
    id: number;
    title: string;
    url: string;
    source_name: string;
    published_at: string;
    engine: string;
    reliability_score: string;
  }>;
}

export interface SitrepData {
  period_hours: number;
  kpis: {
    total_period: number;
    priority_alerts_count: number;
    clusters_count: number;
    bookmarked_period: number;
    graded_period: number;
    telegram_period: number;
    web_feed_period: number;
    weak_signals_count: number;
  };
  theaters_pressure: Array<{
    id: number;
    name: string;
    icon: string;
    count_24h: number;
    count_48h: number;
    articles_count: number;
    unread_count: number;
  }>;
  top_entities: Array<{
    name: string;
    count: number;
    category: string;
    color: string;
  }>;
  clusters: ClusterItem[];
  priority_alerts: Array<{
    id: number;
    title: string;
    source_name: string;
    published_at: string;
    engine: string;
    reliability_score: string;
    tag_name: string;
    tag_color: string;
    matched_term?: string | null;
  }>;
  trends: {
    days: number;
    top_theaters: string[];
    series: Array<Record<string, string | number>>;
    weak_signals: Array<{
      theater: string;
      volume_24h: number;
      avg_daily: number;
      acceleration_ratio: number;
      severity: "high" | "medium";
    }>;
  };
}

export interface EntityDirectoryItem {
  canonical_name: string;
  category: string;
  color: string;
  entity_role: string;
  description: string;
  aliases: string[];
  mentions_period: number;
  mentions_24h: number;
}

export interface EntityDossier {
  canonical_name: string;
  category: string;
  color: string;
  entity_role: string;
  description: string;
  aliases: string[];
  period_days: number;
  total_mentions: number;
  mentions_24h: number;
  avg_daily: number;
  velocity_score: number;
  is_surging: boolean;
  timeline: Array<{ date: string; count: number }>;
  co_occurrences: Array<{ name: string; count: number; category: string; color: string }>;
  top_sources: Array<{ source: string; count: number }>;
  clusters_count: number;
  recent_articles: Array<{
    id: number;
    title: string;
    source_name: string;
    published_at: string;
    engine: string;
    reliability_score: string;
    is_bookmarked: boolean;
  }>;
}

export interface BulletinArticle {
  id: number;
  title: string;
  title_fr?: string | null;
  display_title: string;
  display_content: string;
  url: string;
  safe_url: string;
  source_name: string;
  published_at: string;
  published_display: string;
  sdat_rubrique: string;
  sdat_rubrique_short: string;
  bulletin_order: number;
  bulletin_included: number;
  bulletin_title_override?: string | null;
  bulletin_summary_override?: string | null;
  analyst_note?: string | null;
  reliability_score: string;
  is_priority: boolean;
  has_fulltext: boolean;
  is_translated: boolean;
  has_local_jpeg: boolean;
  duplicate_warning: boolean;
  corroboration_sources: string[];
  workflow_status?: "raw" | "proposed" | "validated" | "rejected";
  proposed_by?: string;
  validated_by?: string;
}

export interface BulletinQualityCheck {
  total_included: number;
  readiness_score: number;
  status: "ready" | "warning" | "needs_work" | "empty";
  checks: Array<{
    code: string;
    severity: "error" | "warning" | "info";
    message: string;
    article_ids: number[];
  }>;
  rubriques_coverage: Record<string, number>;
}

export interface BulletinArchiveItem {
  id: number;
  ref_code: string;
  edition: string;
  edition_date: string;
  period_filter: string;
  density_mode: string;
  chief_note: string;
  articles_count: number;
  docx_path?: string | null;
  created_at: string;
}

export interface BulletinCompareResponse {
  left: { id: number; ref_code: string; edition: string; edition_date: string; articles_count: number };
  right: { id: number; ref_code: string; edition: string; edition_date: string; articles_count: number };
  rubrique_deltas: Array<{
    rubrique: string;
    short_label: string;
    left_count: number;
    right_count: number;
    delta: number;
  }>;
  new_items: Array<{ title: string; source_name: string; rubrique: string; reliability_score: string }>;
  persistent_items: Array<{ title: string; previous_title: string; source_name: string; rubrique: string }>;
  dropped_items: Array<{ title: string; source_name: string; rubrique: string }>;
}

export interface AiStatusResponse {
  provider: "disabled" | "ollama" | "gemini" | "openai_compat";
  available: boolean;
  sovereign_local: boolean;
  detail: string;
  ollama_models: string[];
  openai_models?: string[];
  config: {
    provider: "disabled" | "ollama" | "gemini" | "openai_compat";
    ollama_base_url: string;
    ollama_model: string;
    gemini_api_key: string;
    gemini_model: string;
    openai_compat_base_url: string;
    openai_compat_api_key: string;
    openai_compat_model: string;
    has_gemini_key?: boolean;
    has_openai_key?: boolean;
  };
}

export interface NotificationChannel {
  id: number;
  name: string;
  channel_type: "telegram" | "email" | "webhook";
  config: Record<string, unknown>;
  is_active: number;
  trigger_priority: number;
  trigger_digest: number;
  trigger_sitrep?: number;
  last_sent_at?: string | null;
  last_error?: string | null;
}

// --- TYPES V6.1 : CARTE, DOSSIERS, GRAPHE, PROPAGANDE, RAG, DIFF/PDF, AUDIT ---

export interface GeoHotspot {
  name: string;
  lat: number;
  lon: number;
  country: string;
  geo_type: string;
  color: string;
  articles_count: number;
  urgent_count: number;
  starred_count: number;
  latest_at: string;
  articles: Array<{
    id: number;
    title: string;
    source_name: string;
    published_at: string;
    engine: string;
    reliability_score: string;
    is_urgent: boolean;
    is_bookmarked: boolean;
  }>;
}

export interface TacticalMapResponse {
  hours: number;
  total_geolocated_articles: number;
  hotspots_count: number;
  hotspots: GeoHotspot[];
  corridors: Array<{ id: string; name: string; color: string; points: [number, number][] }>;
  by_country: Array<{ country: string; mentions: number }>;
}

export interface CaseSummary {
  id: number;
  code_ref: string;
  title: string;
  status: "open" | "monitoring" | "closed";
  priority: "low" | "normal" | "high" | "critical";
  theater: string;
  summary: string;
  lead_analyst: string;
  articles_count: number;
  notes_count: number;
  socmint_count?: number;
  created_at: string;
  updated_at: string;
}

export interface CaseTimelineEvent {
  kind: "article" | "note" | "seal" | "socmint";
  timestamp: string;
  display_time: string;
  title: string;
  subtitle: string;
  ref_id: number;
}

export interface CaseDetail extends CaseSummary {
  top_entities: Array<{ name: string; count: number }>;
  top_locations: Array<{ name: string; count: number }>;
  notes: Array<{ id: number; case_id: number; author: string; content: string; created_at: string; created_display: string }>;
  evidence_seals?: EvidenceSealSummary[];
  socmint_investigations?: SocmintInvestigationSummary[];
  iocs?: CyberIocItem[];
  timeline?: CaseTimelineEvent[];
  articles: Array<{
    id: number;
    display_title: string;
    excerpt: string;
    source_name: string;
    published_at: string;
    published_display: string;
    safe_url: string;
    engine: string;
    reliability_score: string;
    workflow_status: string;
    analyst_note?: string;
    analyst_comment?: string;
    added_by?: string;
  }>;
}

export interface EntityGraphResponse {
  days: number;
  nodes_count: number;
  edges_count: number;
  nodes: Array<{
    id: string;
    label: string;
    category: string;
    color: string;
    mentions: number;
    mentions_24h: number;
    velocity: number;
    is_surging: boolean;
  }>;
  edges: Array<{
    source: string;
    target: string;
    weight: number;
    sample_article_ids: number[];
  }>;
}

export interface PropagationAnalysisResponse {
  hours: number;
  patient_zero_chains: Array<{
    cluster_key: string;
    label: string;
    sources_count: number;
    patient_zero_source: string;
    patient_zero_grade: string;
    first_seen_at: string;
    propagation_span_min: number;
    chain: Array<{
      article_id: number;
      source_name: string;
      source_grade: string;
      engine: string;
      title: string;
      published_at: string;
      delay_minutes: number;
      is_patient_zero: boolean;
    }>;
  }>;
  coordinated_campaigns: Array<{
    fingerprint_sample: string;
    similarity_pct: number;
    channels_count: number;
    burst_minutes: number;
    severity: "high" | "medium";
    signal_label: string;
    items: Array<{ id: number; source_name: string; engine: string; published_at: string; title: string }>;
  }>;
  source_ranking: Array<{
    source_name: string;
    articles_count: number;
    patient_zero_hits: number;
    reliability_grade: string;
  }>;
}

export interface ArchiveRagResponse {
  question: string;
  days: number;
  mode: string;
  provider: string;
  answer: string;
  key_points: string[];
  citations: Array<{
    id: number;
    title: string;
    source_name: string;
    published_at: string;
    engine: string;
    reliability_score: string;
    snippet: string;
  }>;
}

export interface PageMonitorItem {
  id: number;
  name: string;
  url: string;
  css_selector?: string | null;
  category: string;
  monitor_type: "page_diff" | "pdf_watch";
  is_active: boolean;
  last_diff_summary?: string | null;
  last_changed_at?: string | null;
  last_checked_at?: string | null;
  last_error?: string | null;
  events_count: number;
}

export interface PageMonitorEvent {
  id: number;
  monitor_id: number;
  diff_text: string;
  detected_pdfs: Array<{ title: string; url: string }>;
  created_at: string;
}

export interface AuditLogItem {
  id: number;
  actor: string;
  role: string;
  action: string;
  target_type: string;
  target_id: string;
  detail: string;
  created_at: string;
  entry_hash?: string;
}

export interface EntityWatchRuleItem {
  id: number;
  canonical_name: string;
  is_active: boolean;
  min_mentions_24h: number;
  min_velocity_ratio: number;
  min_distinct_sources: number;
  cooldown_hours: number;
  channel_ids: number[];
  last_alert_at?: string | null;
  last_peak_value: number;
  category: string;
  color: string;
  entity_role: string;
  mentions_24h: number;
  distinct_sources: number;
  avg_daily_14d: number;
  velocity_ratio: number;
  is_surging_now: boolean;
}

export interface TranslationStatusResponse {
  provider: "unofficial_legacy" | "local_nllb" | "ollama" | "disabled";
  disable_mymemory: boolean;
  allow_unofficial_fallback: boolean;
  two_speed: boolean;
  circuit_breaker_open: boolean;
  completed: number;
  title_only: number;
  failed: number;
  french_native: number;
  pending: number;
  cache_entries: number;
  success_rate_pct: number;
  nllb: {
    mode: "embedded_cpu" | "http_service" | "not_ready";
    ready: boolean;
    runtime_installed: boolean;
    model_dir: string;
    model_files_present: boolean;
    http_base_url: string;
    loaded_in_memory: boolean;
  };
}

export interface MorningSitrepSettings {
  enabled: boolean;
  hour_eat: number;
  period_hours: number;
}

export interface SitrepArchiveItem {
  id: number;
  ref_code: string;
  sitrep_date_eat: string;
  period_hours: number;
  sent_channels_count: number;
  created_at: string;
  summary: {
    executive_summary?: string;
    hotspots_count?: number;
    kpis?: Record<string, number>;
  };
}

export interface MonthlyReportPreview {
  month: string;
  prev_month: string;
  kpis: {
    total: number;
    priority: number;
    translated: number;
    nato_graded: number;
    validated: number;
    rejected: number;
    prev_month_total: number;
    delta_pct: number | null;
    bulletins_count: number;
    sitreps_count: number;
    cases_active_count: number;
    notifications_sent: number;
    audit_events_count: number;
    source_auto_healed_events: number;
    source_error_events: number;
  };
  daily_series: Array<{ date: string; total: number; priority: number; translated: number }>;
  theaters: Array<{ name: string; total: number; priority: number }>;
  sources: Array<{ name: string; total: number; priority: number; reliability_grade: string }>;
  entities: Array<{ name: string; total: number }>;
  bulletins: Array<{ id: number; ref_code: string; edition: string; edition_date: string; articles_count: number }>;
  sitreps: Array<{ id: number; ref_code: string; sitrep_date_eat: string; period_hours: number; sent_channels_count: number }>;
  cases: Array<{ id: number; code_ref: string; title: string; theater: string; status: string; articles_count: number; notes_count: number }>;
}

// === V6.4 TRANSCRIPTION AUDIO / RADIO / TV (WHISPER CPU) ===
export interface AudioLanguageInfo {
  label: string;
  recommended_model: string;
  quality: string;
  warning: string;
}

export interface AudioTranscriberStatus {
  enabled: boolean;
  ready: boolean;
  mode: "embedded_cpu" | "http_service" | "not_installed";
  model: string;
  max_upload_mb: number;
  http_url: string;
  faster_whisper_installed: boolean;
  ffmpeg_installed: boolean;
  ytdlp_installed: boolean;
  languages: Record<string, AudioLanguageInfo>;
  unsupported_languages: Array<{ code: string; label: string; reason: string }>;
}

export interface AudioJobItem {
  id: number;
  source_mode: "upload" | "stream" | "youtube" | string;
  title: string;
  language: string;
  quality_warning: string;
  status: "processing" | "completed" | "failed" | string;
  duration_sec?: number | null;
  transcript_preview?: string | null;
  article_id?: number | null;
  error_msg?: string | null;
  created_at: string;
  completed_at?: string | null;
}

export interface AudioStreamItem {
  id: number;
  name: string;
  stream_url: string;
  language: string;
  category: string;
  duration_sec: number;
  is_active: number;
  last_captured_at?: string | null;
  last_error?: string | null;
}

// === V7.0 PACK CYBER SDAT (OPSEC, CTI IOC, RADAR CVE/CERT-FR, SURFACE .DJ, FORENSIQUE & PREUVES SHA-256) ===

export interface AuditChainVerifyResponse {
  valid: boolean;
  total_entries: number;
  verified_entries: number;
  broken_at_id: number | null;
  head_hash: string;
}

export interface OpsecStatusResponse {
  sovereign_strict_mode: boolean;
  media_proxy_enabled: boolean;
  outbound_proxy_configured: boolean;
  outbound_proxy_masked: string;
  allow_insecure_tls: boolean;
  chief_pin_enabled: boolean;
  effective_ai_provider: string;
  ai_blocked_by_sovereign: boolean;
  effective_translation_provider: string;
  translation_blocked_by_sovereign: boolean;
  tls_certs_present: boolean;
  proxy_cache_files: number;
  audit_chain: AuditChainVerifyResponse;
}

export interface CyberSummaryResponse {
  iocs_total: number;
  advisories_total: number;
  advisories_kev: number;
  advisories_matched: number;
  surface_alerts_open: number;
  evidence_seals_total: number;
  watch_stack_count: number;
  brand_watch_count: number;
  videos_total?: number;
  threat_feeds_regional?: number;
  sanctions_total?: number;
  sovereign_strict_mode: boolean;
  media_proxy_enabled: boolean;
  audit_chain_valid: boolean;
}

export interface CyberIocItem {
  id: number;
  article_id?: number | null;
  ioc_type: string;
  value_raw: string;
  value_defanged: string;
  context_snippet: string;
  source_name?: string;
  confidence: string;
  first_seen_at: string;
  article_title?: string;
}

export interface CyberIocListResponse {
  items: CyberIocItem[];
  counts_by_type: Record<string, number>;
  total: number;
}

export interface CyberAdvisoryItem {
  id: number;
  source: string;
  advisory_id: string;
  title: string;
  cve_ids: string[];
  severity: string;
  is_kev: boolean;
  published_at: string;
  due_date: string;
  url: string;
  summary: string;
  matched_techs: string[];
}

export interface CyberAdvisoryListResponse {
  items: CyberAdvisoryItem[];
  total: number;
  kev_total: number;
  matched_total: number;
}

export interface CyberWatchStackItem {
  id: number;
  name: string;
  vendor: string;
  category: string;
  keywords: string[];
  is_active: boolean;
  created_at?: string;
}

export interface CyberBrandWatchItem {
  id: number;
  name: string;
  keyword: string;
  official_domains: string[];
  category: string;
  is_active: boolean;
  created_at?: string;
}

export interface CyberSurfaceAlertItem {
  id: number;
  alert_type: "crt_lookalike" | "threat_claim" | string;
  brand_name: string;
  indicator: string;
  indicator_defanged: string;
  issuer_or_group: string;
  severity: string;
  detail: string;
  status: "open" | "confirmed" | "false_positive" | "dismissed" | string;
  detected_at: string;
}

export interface CyberSurfaceAlertsResponse {
  items: CyberSurfaceAlertItem[];
  open_count: number;
  total: number;
}

export interface ExifInspectionReport {
  kind: "image";
  filename?: string;
  article_id?: number;
  source_used?: string;
  sha256: string;
  size_bytes: number;
  format: string;
  width: number;
  height: number;
  has_exif: boolean;
  exif_tag_count: number;
  camera_make: string;
  camera_model: string;
  software: string;
  artist: string;
  datetime_original: string;
  gps_lat: number | null;
  gps_lon: number | null;
  date_mismatch_alert: boolean;
  software_edited_alert: boolean;
  anomalies: string[];
  raw_tags: Record<string, string>;
  inspected_at: string;
}

export interface PdfInspectionReport {
  kind: "pdf" | "docx" | "xlsx";
  filename: string;
  sha256: string;
  size_bytes: number;
  page_count: number;
  is_encrypted: boolean;
  metadata: {
    title: string;
    author: string;
    last_modified_by?: string;
    subject: string;
    creator: string;
    producer: string;
    creation_date: string;
    mod_date: string;
  };
  iocs: Array<{ ioc_type: string; value_raw: string; value_defanged: string; confidence: string; context_snippet: string }>;
  anomalies: string[];
  inspected_at: string;
}

export interface EvidenceSealSummary {
  id: number;
  seal_code: string;
  article_id?: number | null;
  case_id?: number | null;
  title?: string;
  source_name?: string;
  source_url?: string;
  captured_by: string;
  bundle_sha256: string;
  media_sha256?: string;
  file_size_bytes: number;
  bundle_filename?: string;
  metadata?: Record<string, unknown>;
  created_at: string;
  created_display?: string;
}

export interface EvidenceVerifyResponse {
  valid: boolean;
  seal_id: number;
  seal_code: string;
  expected_sha256: string;
  actual_sha256: string;
  file_exists: boolean;
  file_size_bytes: number;
  verified_at: string;
  reason: string;
}

// === V8.0 SUITE OSINT XXL & CAPTURE VIDÉO PROBATOIRE ===

export interface VideoArchiverStatus {
  ready: boolean;
  yt_dlp_installed: boolean;
  yt_dlp_version: string;
  ffmpeg_available: boolean;
  ffmpeg_source: string;
  curl_cffi_available: boolean;
  cookies_file_present: boolean;
  max_mb: number;
  archived_count: number;
}

export interface VideoProbeResponse {
  url: string;
  platform: string;
  title: string;
  uploader: string;
  upload_date: string;
  duration_sec: number | null;
  thumbnail_url: string;
  view_count: number | null;
  description: string;
  best_resolution: string;
  available_heights: number[];
}

export interface VideoArchiveItem {
  id: number;
  seal_code: string;
  source_url: string;
  platform: string;
  title: string;
  uploader: string;
  upload_date: string;
  duration_sec: number | null;
  width: number | null;
  height: number | null;
  resolution_label: string;
  filename: string;
  file_size_bytes: number;
  sha256: string;
  thumbnail_url: string;
  quality_mode: string;
  status: "queued" | "downloading" | "processing" | "completed" | "failed" | string;
  progress_pct: number;
  error_msg: string;
  case_id: number | null;
  captured_by: string;
  metadata?: Record<string, unknown>;
  created_at: string;
  completed_at: string | null;
}

export interface VideoVerifyResponse {
  valid: boolean;
  archive_id: number;
  seal_code: string;
  expected_sha256: string;
  actual_sha256: string;
  verified_at: string;
  reason: string;
}

export interface EnrichmentResponse {
  ioc_type: string;
  value_raw: string;
  value_defanged: string;
  risk_score: number;
  risk_level: "critical" | "high" | "medium" | "low" | "info" | string;
  summary: string;
  data: {
    local_ioc_occurrences?: number;
    local_threat_feed_hits?: Array<{ feed_source: string; title: string; actor_or_family: string; severity: string }>;
    dns?: { A: string[]; MX: string[]; NS: string[]; TXT: string[] };
    ptr?: string;
    rdap?: Record<string, unknown>;
    urlhaus?: { listed: boolean; url_count: number };
    malwarebazaar?: { found: boolean; signature?: string; file_type?: string; tags?: string[] };
    virustotal?: Record<string, number>;
    blockchain?: { tx_count: number; total_received_btc: number; balance_btc: number };
    advisories?: Array<{ source: string; advisory_id: string; title: string; is_kev: number }>;
    explorers?: Array<{ label: string; url: string }>;
    signals?: string[];
  };
  enriched_at: string;
  cached: boolean;
}

export interface ThreatFeedItem {
  id: number;
  feed_source: "ransomware_live" | "urlhaus" | string;
  title: string;
  actor_or_family: string;
  country: string;
  sector: string;
  indicator: string;
  indicator_defanged: string;
  severity: string;
  url: string;
  published_at: string;
  is_regional: boolean;
  detail: string;
}

export interface ThreatFeedsResponse {
  items: ThreatFeedItem[];
  total: number;
  regional_total: number;
}

export interface CorrelationResponse {
  cross_case_iocs: Array<{
    ioc_type: string;
    value_raw: string;
    value_defanged: string;
    cases_count: number;
    cases_list: string;
  }>;
  multi_source_iocs: Array<{
    ioc_type: string;
    value_raw: string;
    value_defanged: string;
    articles_count: number;
    sources_count: number;
    sources_list: string;
    last_seen_at: string;
  }>;
  cross_case_entities: Array<{
    entity_name: string;
    cases_count: number;
    cases: string[];
  }>;
  stats: {
    cross_case_iocs_count: number;
    multi_source_iocs_count: number;
    cross_case_entities_count: number;
  };
}

export interface SanctionItem {
  id: number;
  source: string;
  external_id: string;
  name: string;
  aliases: string[];
  entity_type: string;
  program: string;
  nationality: string;
  remarks: string;
  listed_on: string;
}

export interface SanctionsSearchResponse {
  items: SanctionItem[];
  total_in_db: number;
  programs: string[];
}

export interface SanctionEntityMatch {
  sdat_entity: string;
  sdat_category: string;
  sanction_id: string;
  sanction_name: string;
  program: string;
  listed_on: string;
  remarks: string;
}

export interface OsintPivotResponse {
  query: string;
  detected_kind: string;
  local_hits: {
    articles: Array<{ id: number; title: string; source_name: string; published_at: string; engine: string; reliability_score: string }>;
    cases: Array<{ id: number; code_ref: string; title: string; theater: string; status: string; priority: string }>;
    iocs: Array<{ id: number; ioc_type: string; value_defanged: string; source_name: string; first_seen_at: string }>;
    sanctions: SanctionItem[];
  };
  wayback: { available: boolean; url: string; timestamp?: string; status?: string } | null;
  dorks: Array<{ label: string; query: string; url: string }>;
  pivots: Array<{ label: string; url: string }>;
}

export interface SolarChronoResponse {
  lat: number;
  lon: number;
  datetime_utc: string;
  solar_elevation_deg: number;
  solar_azimuth_deg: number;
  sun_compass: string;
  shadow_azimuth_deg: number;
  shadow_compass: string;
  shadow_length_ratio: number | null;
  is_daylight: boolean;
  verdict: string;
}

// === V8.1 / V8.2 POSTE AUTONOME DE VÉRIFICATION MÉDIA & LABO FORENSIQUE SDAT ===

export interface VerifyMemoryMatch {
  verify_id: number;
  verify_code: string;
  frame_index: number;
  title: string;
  platform: string;
  verdict_level: string;
  earliest_date_found: string;
  created_at: string;
  distance: number;
  match_kind: string;
  mirrored: boolean;
}

export interface VerifyOcrReport {
  engine: string;
  scope?: string;
  raw_text: string;
  lines: string[];
  translated_fr: string;
  dates_found: string[];
  handles_found: string[];
  iocs: Array<{ ioc_type: string; value_defanged: string }>;
  ocr_at?: string;
}

export interface WeatherChronoResponse {
  location_name: string;
  lat: number;
  lon: number;
  date: string;
  hour_local: number;
  tz_offset_hours: number;
  weather: {
    available: boolean;
    blocked_by_sovereign_mode: boolean;
    source: string;
    weather_code?: number;
    condition_fr?: string;
    temperature_c?: number | null;
    precipitation_mm?: number | null;
    cloud_cover_pct?: number | null;
    wind_kmh?: number | null;
    daily_rain_sum_mm?: number | null;
    daily_temp_max_c?: number | null;
    daily_temp_min_c?: number | null;
    sunrise_utc?: string;
    sunset_utc?: string;
    error?: string;
  };
  solar: SolarChronoResponse;
  checklist: string[];
  checked_at: string;
}

export interface VerifySealResponse {
  seal_id: number;
  seal_code: string;
  bundle_sha256: string;
  media_sha256: string;
  certificate_url: string;
  verification: MediaVerificationDetail;
}

export interface VideoKeyframeItem {
  index: number;
  filename: string;
  width: number;
  height: number;
  approx_sec: number | null;
  sharpness_score?: number;
  is_recommended?: boolean;
  dhash_hex: string;
  phash_hex?: string;
  local_match?: {
    fingerprint_id: number;
    article_id?: number | null;
    title: string;
    source: string;
    url: string;
    published_at: string;
    distance: number;
    mirrored?: boolean;
  } | null;
  verify_memory_match?: VerifyMemoryMatch | null;
}

export interface ReverseSearchFrameResult {
  blocked_by_sovereign_mode: boolean;
  searched_at: string;
  earliest_web_date: string;
  earliest_web_source: string;
  roi_asset?: string;
  roi_label?: string;
  roi_frame_index?: number;
  roi_box?: { norm: { x: number; y: number; w: number; h: number }; px: number[]; width: number; height: number };
  roi_ocr?: VerifyOcrReport;
  tineye: {
    status: string;
    count: number;
    search_url: string;
    items: Array<{ crawl_date: string; domain: string; url: string; title: string; size: string }>;
  };
  yandex: {
    status: string;
    count: number;
    total_raw?: number;
    search_url: string;
    items: Array<{ title: string; url: string; domain: string; size: string; inferred_date: string }>;
  };
  google_lens: {
    status: string;
    count: number;
    search_url: string;
    items: Array<{ title: string; url: string; domain: string; inferred_date: string }>;
  };
  baidu: {
    status: string;
    count: number;
    search_url: string;
    items: Array<{ title: string; url: string; domain: string }>;
  };
  manual_links: {
    tineye: string;
    yandex: string;
    google_lens: string;
    bing: string;
  };
}

export interface MediaVerificationSummary {
  id: number;
  verify_code: string;
  media_type: "image" | "video" | string;
  input_mode: "url" | "upload" | string;
  source_url: string;
  title: string;
  platform: string;
  uploader: string;
  upload_date: string;
  main_asset: string;
  ela_asset: string;
  sha256: string;
  file_size_bytes: number;
  earliest_date_found: string;
  earliest_source: string;
  verdict_level: "recycled_old" | "edited_or_ai" | "recent_or_new" | "unverified" | string;
  verdict_text: string;
  case_id?: number | null;
  seal_id?: number | null;
  seal_code?: string;
  captured_by: string;
  created_at: string;
}

export interface MediaVerificationDetail extends MediaVerificationSummary {
  keyframes: VideoKeyframeItem[];
  forensics: {
    exif?: ExifInspectionReport;
    c2pa?: { has_c2pa: boolean; has_ai_marker: boolean; has_editor_marker: boolean; markers: string[] };
    local_dhash?: {
      dhash_hex: string;
      dhash_mirror_hex: string;
      phash_hex?: string;
      center_dhash_hex?: string;
      local_match?: VideoKeyframeItem["local_match"];
      verify_memory_match?: VerifyMemoryMatch | null;
    };
    auto_crop?: { trimmed: boolean; orig_size?: number[]; cropped_size?: number[]; asset?: string };
    ela_stats?: { quality: number; scale: number; anomaly_score: number; p98_median_ratio: number; verdict: string };
    noise_asset?: string;
    clones_asset?: string;
    clone_report?: { checked: boolean; suspicious: boolean; clusters_count: number; matched_pairs: number; summary?: string };
    dqt_fft?: {
      is_jpeg: boolean;
      estimated_quality: number | null;
      platform_signature: string;
      luma_table_head?: number[];
      fft_hf_ratio: number | null;
      fft_note: string;
    };
    ocr?: VerifyOcrReport;
    spectrogram_asset?: string;
    audio_transcript?: {
      language: string;
      language_label: string;
      quality_warning: string;
      audio_asset: string;
      status: string;
      transcript: string;
      translated_fr: string;
      duration_sec: number | null;
      error?: string;
      transcribed_at: string;
    };
    weather_chrono?: WeatherChronoResponse;
    archive_links?: { wayback_save?: string; wayback_history?: string; archive_today?: string };
    wayback_archive?: {
      source_url: string;
      status: string;
      snapshot_url: string;
      wayback_save_url: string;
      wayback_history_url: string;
      archive_today_url: string;
      note?: string;
      archived_at: string;
    };
    video_container?: {
      creation_time: string;
      encoder: string;
      major_brand: string;
      duration_sec: number | null;
      resolution: string;
      gps_iso6709: string;
      anomalies: string[];
      deep_probe?: {
        probe_tool: string;
        format_name: string;
        bit_rate_kbps: number | null;
        video_codec: string;
        video_profile: string;
        pix_fmt: string;
        fps: string;
        has_audio: boolean;
        audio_codec: string;
        audio_sample_rate: number | null;
        audio_channels: number | null;
        tags: Record<string, string>;
        editing_flags: string[];
      };
      c2pa?: { has_c2pa: boolean; has_ai_marker: boolean; has_editor_marker: boolean; markers: string[] };
    };
    platform_upload_date?: string;
    platform_view_count?: number | null;
  };
  reverse_results: Record<string, ReverseSearchFrameResult>;
}

// === V9.0 CENTRE SOCMINT & ANTI-AVATAR (SOCKPUPPET UNMASKER) ===

export interface SocmintInvestigationSummary {
  id: number;
  case_code: string;
  target_handle: string;
  target_kind: "username" | "avatar" | "telegram" | "social_url" | "thread" | "stylometry" | "chronobiology" | string;
  risk_score: number;
  risk_level: "low" | "medium" | "high" | "critical" | string;
  summary: string;
  avatar_asset: string;
  case_id?: number | null;
  linked_case_code?: string | null;
  bundle_sha256?: string;
  seal_id?: number | null;
  captured_by: string;
  created_at: string;
  created_display?: string;
}

export interface SocmintInvestigationDetail extends SocmintInvestigationSummary {
  avatar_dhash?: string;
  avatar_phash?: string;
  avatar_center_dhash?: string;
  data: Record<string, unknown>;
}

export interface SocmintVerifyResponse {
  valid: boolean;
  investigation_id: number;
  case_code: string;
  expected_sha256: string;
  actual_sha256: string;
  file_exists: boolean;
  file_size_bytes: number;
  seal_id?: number | null;
  audit_chain_valid: boolean;
  verified_at: string;
  reason: string;
}

export interface UsernameHuntHit {
  platform: string;
  category: string;
  url: string;
  username: string;
  display_name: string;
  bio: string;
  avatar_url: string;
  secondary_handles: string[];
  emails: string[];
  links: string[];
  verified_method: string;
  is_mutation?: boolean;
}

export interface UsernameHuntResponse {
  username: string;
  email_input?: string;
  blocked_by_sovereign_mode: boolean;
  platforms_checked: number;
  hits_count: number;
  hits: UsernameHuntHit[];
  telemetry?: {
    found: number;
    not_found: number;
    rate_limited: number;
    waf_blocked: number;
    network_errors: number;
    skipped: number;
  };
  network_degraded?: boolean;
  mutations_suggested: string[];
  discovered_pivots: {
    secondary_handles: string[];
    emails: string[];
    avatars: Array<{ platform: string; url: string; display_name: string }>;
  };
  scanned_at: string;
  investigation?: SocmintInvestigationDetail;
}

export interface AvatarForensicsResponse {
  sha256: string;
  avatar_url: string;
  avatar_asset: string;
  grid_asset: string;
  noise_asset?: string;
  geometry: {
    width: number;
    height: number;
    aspect_ratio: number;
    is_square: boolean;
    is_ai_standard_dim: boolean;
    eye_symmetry_corr: number;
    eye_zone_contrast: number;
    yunet_active?: boolean;
    face_detected?: boolean;
    face_confidence?: number;
    stylegan_eye_alignment_err?: number | null;
    eye_tilt_deg?: number | null;
    onnx_classifier_active?: boolean;
    onnx_ai_probability?: number | null;
  };
  exif: ExifInspectionReport & { user_comment?: string; iptc_xmp?: Record<string, string> };
  c2pa: {
    has_c2pa: boolean;
    c2pa_verdict?: "authentic_capture" | "ai_generated" | "present_unclassified" | "none" | string;
    c2pa_actions?: string[];
    c2pa_claim_generator?: string;
    iptc_digital_source_type?: string;
    png_ai_chunks?: string[];
    has_ai_marker: boolean;
    has_editor_marker: boolean;
    markers: string[];
  };
  dqt_fft: {
    is_jpeg: boolean;
    estimated_quality: number | null;
    platform_signature: string;
    fft_hf_ratio: number | null;
    fft_radial_slope?: number | null;
    fft_periodic_peak_z?: number | null;
    fft_anisotropy?: number | null;
    srm_noise_std?: number | null;
    srm_rgb_corr?: number | null;
    fft_note: string;
  };
  hashes?: {
    dhash_hex: string;
    dhash_mirror_hex: string;
    phash_hex: string;
    phash_mirror_hex: string;
    center_dhash_hex: string;
  };
  cluster_matches: Array<{
    source: string;
    id: number;
    ref_code: string;
    target: string;
    distance: number;
    match_kind: string;
    created_at: string;
  }>;
  ai_face_score: number;
  overall_risk: number;
  signals: string[];
  verdict: string;
  investigation?: SocmintInvestigationDetail;
}

export interface ChronobiologySingleProfile {
  total_events: number;
  date_range: [string, string];
  heatmap_7x24_utc: number[][];
  hour_histogram_utc: number[];
  sleep_window_utc: string;
  sleep_window_eat: string;
  sleep_plateau_windows?: number;
  inferred_tz_offset: number;
  inferred_tz_label: string;
  tz_confidence?: "high" | "medium" | "low" | string;
  claimed_tz_offset: number;
  tz_delta_hours: number;
  tz_mismatch_alert: boolean;
  peak_hour_utc: number;
  peak_hour_eat: number;
  diurnal_cv?: number | null;
  bot_score: number;
  bot_flags: string[];
  verdict: string;
}

export interface ChronobiologyResponse {
  label_a: string;
  profile_a: ChronobiologySingleProfile;
  comparison_b?: {
    label_b: string;
    events_b: number;
    inferred_tz_b: string;
    sleep_window_b_eat: string;
    rhythm_correlation_pct: number;
    rapid_relays_15min: number;
    exact_collisions_5s: number;
    relay_expected_random?: number;
    relay_p_value?: number;
    same_sleep_cycle: boolean;
    sockpuppet_significant?: boolean;
    verdict: string;
  } | null;
  analyzed_at: string;
  investigation?: SocmintInvestigationDetail;
}

export interface TelegramScanResponse {
  handle: string;
  channel_url: string;
  title: string;
  bio: string;
  subscribers: string;
  avatar_url: string;
  pages_fetched?: number;
  posts_analyzed: number;
  forward_ratio_pct: number;
  amplification_centrality?: {
    unique_forwarded_sources: number;
    top_source_share_pct: number;
  };
  top_forwarded_sources: Array<{ source: string; count: number }>;
  top_mentions: Array<{ handle: string; count: number }>;
  top_hashtags: Array<{ tag: string; count: number }>;
  top_external_domains: Array<{ domain: string; count: number }>;
  phones_found: string[];
  iocs: Array<{ ioc_type: string; value_defanged: string }>;
  recent_posts: Array<{ post_id?: string; datetime: string; text: string; views: string; forwarded_from: string }>;
  stylometry_corpus_sample: string;
  chronobiology: ChronobiologyResponse | null;
  risk_score: number;
  scanned_at: string;
  investigation?: SocmintInvestigationDetail;
}

export interface SocialProfileUrlResponse {
  url: string;
  platform: string;
  title: string;
  author: string;
  handle: string;
  upload_date: string;
  description: string;
  view_count?: number | null;
  like_count?: number | null;
  comment_count?: number | null;
  thumbnail: string;
  hashtags: string[];
  mentions: string[];
  emails?: string[];
  links?: string[];
  phones: string[];
  iocs: Array<{ ioc_type: string; value_defanged: string }>;
  archive_links: { wayback_save?: string; wayback_history?: string; archive_today?: string };
  telegram_scan?: TelegramScanResponse | null;
  profiled_at: string;
  investigation?: SocmintInvestigationDetail;
}

export interface ThreadAnalyzeResponse {
  platform: string;
  detected_format?: string;
  lines_count: number;
  top_authors: Array<{ name: string; count: number }>;
  top_mentions: Array<{ handle: string; count: number }>;
  top_hashtags: Array<{ tag: string; count: number }>;
  urls: string[];
  phones: string[];
  emails: string[];
  iocs: Array<{ ioc_type: string; value_defanged: string }>;
  copypaste_clusters: Array<{
    count: number;
    distinct_authors?: number;
    cluster_kind?: "multi_account_astroturfing" | "self_spam_flood" | string;
    sample_text: string;
  }>;
  influence_tone_hits: Record<string, string[]>;
  chronobiology: ChronobiologyResponse | null;
  risk_score: number;
  summary: string;
  analyzed_at: string;
  investigation?: SocmintInvestigationDetail;
}

export interface StylometryResponse {
  unknown_label: string;
  detected_language?: string;
  cosine_delta_method?: string;
  statistical_reliability?: "low" | "medium" | "high" | string;
  unknown_stats: {
    word_count: number;
    sentence_count: number;
    avg_word_len: number;
    avg_sent_words: number;
    lexical_richness: number;
    guiraud_index?: number;
    top_emojis: string[];
    tics: string[];
  };
  rankings: Array<{
    candidate_name: string;
    word_count: number;
    avg_word_len: number;
    avg_sent_words: number;
    guiraud_index?: number;
    top_emojis: string[];
    tics: string[];
    score_pct: number;
    char_ngram_pct: number;
    burrows_delta_pct: number;
    structure_pct: number;
    emoji_overlap_pct: number | null;
    ci_95_low?: number;
    ci_95_high?: number;
    impostor_win_rate_pct?: number;
    shared_emojis: string[];
    shared_tics: string[];
    shared_distinctive_words: string[];
    verdict: string;
  }>;
  top_match: StylometryResponse["rankings"][number];
  pairwise_matrix: Array<{ account_a: string; account_b: string; score_pct: number }>;
  confidence_note: string;
  analyzed_at: string;
  investigation?: SocmintInvestigationDetail;
}

export interface CibCampaignsResponse {
  hours_analyzed: number;
  window_minutes: number;
  campaigns_detected: number;
  press_syndications_filtered?: number;
  campaigns: Array<{
    campaign_key: string;
    campaign_kind?: string;
    headline: string;
    patient_zero_source: string;
    patient_zero_at: string;
    patient_zero_article_id: number;
    distinct_sources_count: number;
    burst_span_minutes: number;
    coordination_score: number;
    signals?: {
      telegram_relay?: boolean;
      cross_platform?: boolean;
      recycled_media?: boolean;
      co_shared_url?: boolean;
    };
    disarm_tags: string[];
    amplifiers: Array<{ article_id: number; source: string; engine: string; published_at: string; delay_min: number }>;
  }>;
  analyzed_at: string;
}

export interface SocmintDorksResponse {
  query: string;
  city: string;
  date_from: string;
  date_to: string;
  dorks: Array<{ platform: string; query: string; url: string }>;
}

export interface FacebookVaultedImage {
  url: string;
  local_path: string;
  sha256: string;
  dhash: string;
  phash: string;
  center_dhash?: string;
  width: number;
  height: number;
  byte_size: number;
  vaulted_at?: string;
}

export interface FacebookWatchedPage {
  id: number;
  page_handle: string;
  page_url: string;
  display_name: string;
  followers_label: string;
  followers_count?: number | null;
  bio: string;
  bio_clean?: string;
  avatar_url: string;
  avatar_local_path?: string;
  avatar_sha256?: string;
  avatar_dhash?: string;
  category: string;
  rss_url: string;
  sync_to_desk: number;
  is_active: number;
  last_polled_at?: string | null;
  last_status: string;
  last_error: string;
  consecutive_failures?: number;
  posts_count: number;
  drift_events_count?: number;
  deleted_posts_count?: number;
  created_at: string;
}

export interface FacebookPagePost {
  id: number;
  page_id: number;
  post_uid: string;
  post_url: string;
  author_name: string;
  text_content: string;
  original_text_content?: string;
  published_at: string;
  reactions_count: number;
  comments_count: number;
  shares_count: number;
  images: string[];
  local_images: FacebookVaultedImage[];
  hashtags: string[];
  mentions: string[];
  phones: string[];
  iocs: Array<{ ioc_type: string; value_defanged: string }>;
  source_method: string;
  is_deleted?: number;
  deleted_detected_at?: string | null;
  deletion_reason?: string;
  last_seen_at?: string | null;
  missing_polls?: number;
  is_edited?: number;
  edit_count?: number;
  edited_detected_at?: string | null;
  captured_at: string;
  page_handle?: string;
  page_display_name?: string;
  page_avatar_url?: string;
  page_avatar_local_path?: string;
  page_avatar_sha256?: string;
  page_home_url?: string;
}

export interface FacebookPollResult {
  page: FacebookWatchedPage;
  new_posts: number;
  updated_posts: number;
  total_posts: number;
  drift_events_created?: number;
  status: string;
  error: string;
}

export interface FacebookPostsFeedResponse {
  posts_count: number;
  posts: FacebookPagePost[];
  stats?: {
    vaulted_media_count: number;
    deleted_posts_count: number;
    edited_posts_count: number;
    unacknowledged_events_count: number;
  };
  stylometry_corpus_sample: string;
  chronobiology: ChronobiologyResponse | null;
}

export interface FacebookPageEvent {
  id: number;
  page_id: number;
  event_type:
    | "name_changed"
    | "avatar_changed"
    | "bio_changed"
    | "followers_spike"
    | "post_deleted"
    | "post_restored"
    | "post_edited"
    | "page_unavailable"
    | "page_restored"
    | string;
  severity: "high" | "medium" | "low" | string;
  title: string;
  old_value: string;
  new_value: string;
  post_id?: number | null;
  meta: Record<string, unknown>;
  acknowledged: number;
  detected_at: string;
  page_handle?: string;
  page_display_name?: string;
  page_avatar_local_path?: string;
  page_avatar_url?: string;
}

export interface FacebookEventsResponse {
  events_count: number;
  unacknowledged_count: number;
  events: FacebookPageEvent[];
}

export interface FacebookPageSnapshot {
  id: number;
  page_id: number;
  display_name: string;
  followers_label: string;
  followers_count?: number | null;
  bio_clean: string;
  avatar_sha256: string;
  avatar_local_path: string;
  posts_count: number;
  status: string;
  captured_at: string;
}

export interface FacebookPostStatusCheck {
  post_id: number;
  verdict: "deleted" | "online" | "inconclusive" | string;
  reason: string;
  is_deleted: boolean;
  event_created?: boolean;
}

export interface FacebookPageDeletionCheckResponse {
  page_id: number;
  checked: number;
  deleted_found: number;
  results: FacebookPostStatusCheck[];
}

// === V9.5 MODULES D'ANALYSE IA À LA DEMANDE (R1-R5 + CACHE PASSIF) ===

export type AiWindowHours = 6 | 12 | 24;

export interface AiModuleCacheResponse<T = unknown> {
  cached: boolean;
  cache_key: string;
  cached_at: string | null;
  data: T | null;
}

// R1. Détecteur de Narratifs & Liens de Propagande (SITREP → Narratifs)
export interface NarrativeStepItem {
  horodatage: string;
  source: string;
  canal_type: "officiel" | "presse" | "militant_osint" | string;
  etape: "source_initiale" | "relais" | "derive_angle" | string;
  angle_observe: string;
  article_id?: number | null;
}

export interface NarrativeContradictionItem {
  sujet: string;
  version_medias_officiels: string;
  version_canaux_militants: string;
  article_ids: number[];
}

export interface NarrativeItem {
  narrative_title: string;
  these_poussee: string;
  elements_de_langage: string[];
  acteurs_amplificateurs: string[];
  chronologie_reprise: NarrativeStepItem[];
  contradictions_factuelles: NarrativeContradictionItem[];
  article_ids: number[];
}

export interface SitrepNarrativesResponse {
  window_summary: string;
  narratives: NarrativeItem[];
  cache_key: string;
  hours: number;
  sources_breakdown: {
    press_official: number;
    telegram: number;
    facebook: number;
    total_analyzed: number;
  };
  cached: boolean;
  cached_at: string;
  facebook_post_ids: number[];
}

// R2. Mise en Lien & Filiation d'une Dépêche (Desk → Liens & Contexte IA)
export interface ContextLinkItem {
  titre: string;
  detail: string;
  article_ids: number[];
}

export interface SuggestedCaseItem {
  case_id: number | null;
  code_ref: string;
  title: string;
  raison: string;
}

export interface ArticleContextCandidate {
  id: number;
  title: string;
  title_fr?: string | null;
  source_name: string;
  published_at: string;
  engine?: string;
  reliability_score?: string;
  score?: number;
}

export interface ArticleContextLinksResponse {
  article_id?: number;
  synthese_filiation: string;
  liens_causaux: ContextLinkItem[];
  contradictions_sources: ContextLinkItem[];
  evolution_precedents_jours: ContextLinkItem[];
  dossier_suggere: SuggestedCaseItem | null;
  candidates_articles: ArticleContextCandidate[];
  cache_key: string;
  cached: boolean;
  cached_at: string;
}

// R3. Synthèse Comparée Multi-Sources par Cluster (Desk & SITREP)
export interface ConfirmedFactItem {
  fait: string;
  sources: string[];
  article_ids: number[];
}

export interface DivergentPointItem {
  point: string;
  versions_en_presence: string;
  statut: "divergent" | "non_confirme" | string;
  article_ids: number[];
}

export interface SourceAngleItem {
  source_name: string;
  article_id: number | null;
  angle_editorial: string;
  biais_detecte: string;
  tons_ou_cadre: string;
}

export interface ClusterCompareSourceMeta {
  id?: number;
  article_id?: number;
  source_name: string;
  reliability_grade?: string;
  reliability_score?: string;
  engine?: string;
  published_at: string;
  title: string;
  title_fr?: string | null;
  url?: string;
}

export interface ClusterComparisonResponse {
  evenement_resume: string;
  faits_confirmes_par_tous: ConfirmedFactItem[];
  points_divergents_ou_non_confirmes: DivergentPointItem[];
  angles_biais_par_source: SourceAngleItem[];
  cache_key: string;
  cluster_key: string;
  sources_count: number;
  coverage_status: "partial" | "nominal" | "capped" | string;
  coverage_note: string;
  sources_meta: ClusterCompareSourceMeta[];
  cached: boolean;
  cached_at: string;
}

// R4. Pré-sélection Intelligente « Top 10 Revue » (Revue SDAT)
export type Top10DecisionStatus = "pending" | "accepted" | "rejected";

export interface Top10SuggestionItem {
  article_id: number;
  rubrique: string;
  justification: string;
  priorite_rang: number;
  decision: Top10DecisionStatus;
  title?: string;
  title_fr?: string | null;
  source_name?: string;
  published_at?: string;
  ai_cluster_id?: string | null;
  reliability_score?: string;
  is_bookmarked?: boolean;
}

export interface BulletinTop10Response {
  edition_resume: string;
  suggestions: Top10SuggestionItem[];
  cache_key: string;
  hours?: number;
  edition?: string;
  titles_analyzed?: number;
  clusters_analyzed?: number;
  cached: boolean;
  cached_at: string;
}

export interface Top10DecideResponse {
  article_id: number;
  decision: "accept" | "reject" | "accepted" | "rejected" | string;
  status?: Top10DecisionStatus;
  rubrique?: string | null;
  workflow_status?: string;
  is_bookmarked?: boolean;
  bulletin_included?: number | boolean;
  cache_updated?: boolean;
  message?: string;
}

// R5. Graphe de Relations Sémantiques Qualifiées (Cibles → Graphe)
export type SemanticRelationCategory =
  | "hostile"
  | "cooperation"
  | "diplomatie"
  | "economie"
  | "operation"
  | "autre";

export interface SemanticRelationItem {
  source_actor: string;
  relation_label: string;
  relation_category: SemanticRelationCategory;
  target_actor: string;
  evidence: string;
  article_ids: number[];
}

export interface SemanticExtraNode {
  id: string;
  label: string;
  category: string;
  color: string;
  mentions: number;
  is_ai_node: boolean;
}

export interface SemanticGraphResponse {
  summary: string;
  relations: SemanticRelationItem[];
  extra_nodes: SemanticExtraNode[];
  cache_key: string;
  hours?: number;
  articles_analyzed?: number;
  cached: boolean;
  cached_at: string;
}

// === V9.5 COPILOTE OPÉRATIONNEL PROACTIF « MODE JARVIS » (SDAT DJIBOUTI) ===

export type JarvisWindowHours = 6 | 12 | 24 | 48;
export type JarvisBriefingSlot = "midday" | "evening" | "manual";
export type JarvisConcordanceStatus = "active" | "acknowledged" | "dismissed";

export interface JarvisSourceRef {
  ref_id: string;
  source_type: "article" | "fb_post" | "fb_event" | "ioc" | "surface" | "advisory" | "threat_feed" | "diff" | string;
  source_id: number;
  title: string;
  source_name: string;
  published_at: string;
  url?: string | null;
}

export interface JarvisZoneSummary {
  zone_id: string;
  zone_label: string;
  ring?: number;
  ring_label?: string;
  concordances_count: number;
  critical_count: number;
  high_count?: number;
  max_score: number;
  active_fluxes: string[];
  latest_seen_at?: string | null;
}

export interface JarvisConcordanceAiAnalysis {
  threat_assessment: string;
  zone_impact: string;
  cross_flux_synthesis: string;
  recommended_actions: string[];
  cited_refs: string[];
}

export interface JarvisConcordance {
  concordance_key: string;
  zone_id: string;
  zone_label: string;
  ring?: number;
  ring_label?: string;
  threat_type: string;
  severity: "critical" | "high" | "medium" | "low" | string;
  threat_score: number;
  title: string;
  summary_deterministic: string;
  ai_analysis?: JarvisConcordanceAiAnalysis | null;
  source_refs: string[];
  verified_sources?: JarvisSourceRef[];
  flux_types: string[];
  entities: string[];
  geo_points?: string[];
  state_hash: string;
  llm_analyzed: boolean;
  llm_state_hash?: string;
  status: JarvisConcordanceStatus | string;
  first_seen_at: string;
  last_seen_at: string;
  created_at?: string;
  updated_at?: string;
  expires_at?: string;
}

export interface JarvisBriefing {
  briefing_key: string;
  slot: JarvisBriefingSlot | string;
  briefing_date_eat: string;
  window_hours: number;
  llm_used: boolean;
  cached: boolean;
  fallback_reason?: string | null;
  provider: string;
  model: string;
  stripped_citations_count: number;
  headline: string;
  executive_brief: string;
  priority_zones: string[];
  watchpoints_next_12h: string[];
  cited_refs: string[];
  verified_sources: JarvisSourceRef[];
  created_at: string;
  expires_at: string;
}

export interface JarvisQueryResponse {
  query_hash: string;
  question: string;
  zone_filter: string;
  window_hours: number;
  llm_used: boolean;
  cached: boolean;
  fallback_reason?: string | null;
  provider: string;
  model: string;
  stripped_citations_count: number;
  answer: string;
  key_findings: string[];
  confidence_note: string;
  cited_refs: string[];
  verified_sources: JarvisSourceRef[];
  created_at: string;
  expires_at: string;
}

export interface JarvisBudgetStatus {
  monthly_budget_usd: number;
  monthly_spent_usd: number;
  monthly_remaining_usd: number;
  monthly_pct: number;
  daily_soft_cap_usd: number;
  daily_spent_usd: number;
  daily_calls: number;
  daily_max_calls: number;
  total_input_tokens: number;
  total_output_tokens: number;
  auto_calls_today: number;
  circuit_breaker_open: boolean;
  circuit_reason?: string | null;
  provider: string;
  model: string;
  sovereign_strict_mode: boolean;
  last_auto_trigger_at?: string | null;
}

export interface JarvisSettings {
  monthly_budget_usd: number;
  daily_soft_cap_usd: number;
  daily_max_calls: number;
  min_auto_cooldown_minutes: number;
  auto_analyze_critical: boolean;
  auto_trigger_threshold: number;
  proactive_briefings_enabled: boolean;
  midday_hour_eat: number;
  evening_hour_eat: number;
  price_per_1m_input_usd?: number;
  price_per_1m_output_usd?: number;
  max_prompt_chars?: number;
}

export interface JarvisOverviewResponse {
  generated_at: string;
  window_hours: number;
  zones: JarvisZoneSummary[];
  concordances: JarvisConcordance[];
  latest_briefings: {
    midday?: JarvisBriefing | null;
    evening?: JarvisBriefing | null;
    manual?: JarvisBriefing | null;
  };
  budget: JarvisBudgetStatus;
  settings: JarvisSettings;
}

export interface JarvisCorrelateResponse {
  status: string;
  window_hours: number;
  concordances_count: number;
  critical_count: number;
  auto_llm_triggered: boolean;
  llm_analyzed_key?: string | null;
  fallback_reason?: string | null;
  concordances: JarvisConcordance[];
  budget: JarvisBudgetStatus;
}

export interface JarvisAnalyzeResponse {
  concordance_key: string;
  llm_used: boolean;
  cached: boolean;
  fallback_reason?: string | null;
  provider: string;
  model: string;
  stripped_citations_count: number;
  analysis: JarvisConcordanceAiAnalysis;
  verified_sources: JarvisSourceRef[];
}

export interface JarvisStatusPatchResponse {
  status: string;
  concordance_key: string;
  new_status: JarvisConcordanceStatus | string;
}
