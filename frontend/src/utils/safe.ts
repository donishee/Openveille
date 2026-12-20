export const NATO_OPTIONS = [
  { code: "", label: "Non coté" },
  { code: "A1", label: "A1 — Source fiable • Confirmé" },
  { code: "A2", label: "A2 — Source fiable • Probable" },
  { code: "B1", label: "B1 — Habituellement fiable • Confirmé" },
  { code: "B2", label: "B2 — Habituellement fiable • Probable" },
  { code: "C3", label: "C3 — Assez fiable • Possible / À recouper" },
  { code: "D4", label: "D4 — Peu fiable • Douteux / Propagande" },
  { code: "F6", label: "F6 — Non évaluable" },
] as const;

export const SOURCE_GRADE_OPTIONS = [
  { code: "", label: "Non classée" },
  { code: "A", label: "A — Fiable (Officiel / Référence)" },
  { code: "B", label: "B — Habituellement fiable" },
  { code: "C", label: "C — Assez fiable (OSINT / À recouper)" },
  { code: "D", label: "D — Peu fiable / Propagande" },
  { code: "E", label: "E — Non fiable" },
  { code: "F", label: "F — Non évaluable" },
] as const;

export const ENGINE_META: Record<string, { label: string; short: string; color: string }> = {
  google: { label: "Google News", short: "G News", color: "#3b82f6" },
  bing: { label: "Bing News", short: "Bing", color: "#06b6d4" },
  yahoo: { label: "Yahoo News", short: "Yahoo", color: "#a855f7" },
  gdelt: { label: "GDELT 2.0", short: "GDELT", color: "#f59e0b" },
  telegram: { label: "Telegram OSINT", short: "Telegram", color: "#0ea5e9" },
  facebook: { label: "Pages Facebook Publiques", short: "Facebook", color: "#2563eb" },
  direct: { label: "Flux RSS Direct", short: "RSS Direct", color: "#10b981" },
  web_feed: { label: "Web Feed (Sans RSS)", short: "Web Feed", color: "#ec4899" },
  youtube: { label: "YouTube OSINT", short: "YouTube", color: "#dc2626" },
  monitor: { label: "Veille Page / PDF", short: "Diff / PDF", color: "#14b8a6" },
  audio_transcript: { label: "Audio / Radio Whisper", short: "Audio Whisper", color: "#f97316" },
  rss_regional: { label: "Desks Régionaux", short: "Régional", color: "#8b5cf6" },
};

export const SDAT_RUBRIQUES = [
  "I. SITUATION SÉCURITAIRE & OPÉRATIONS",
  "II. CORRIDOR MER ROUGE & SÉCURITÉ MARITIME",
  "III. DIPLOMATIE, IGAD & RELATIONS BILATÉRALES",
  "IV. ÉCONOMIE, PORTS & INFRASTRUCTURES STRATÉGIQUES",
  "V. VEILLE RÉGIONALE & SIGNAUX FAIBLES",
] as const;

/**
 * Nettoie une URL d'article et impose STRICTEMENT les protocoles http: ou https:
 * (bloque définitivement javascript:, data:, vbscript:, file:).
 */
export function getCleanArticleUrl(rawUrl?: string | null): string {
  if (!rawUrl || typeof rawUrl !== "string") return "#";
  let candidate = rawUrl.trim();

  try {
    const parsed = new URL(candidate);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return "#";
    }
    if (parsed.hostname.includes("consent.google.com") && parsed.searchParams.has("continue")) {
      candidate = parsed.searchParams.get("continue") || "";
    } else if (parsed.hostname.includes("google.") && parsed.pathname === "/url") {
      candidate = parsed.searchParams.get("url") || parsed.searchParams.get("q") || candidate;
    }

    const finalParsed = new URL(candidate);
    if (finalParsed.protocol !== "http:" && finalParsed.protocol !== "https:") {
      return "#";
    }
    return finalParsed.toString();
  } catch {
    return "#";
  }
}

export function sanitizeHexColor(color?: string | null, fallback = "#3b82f6"): string {
  if (!color || typeof color !== "string") return fallback;
  const trimmed = color.trim();
  if (/^#[0-9a-fA-F]{6}$/.test(trimmed) || /^#[0-9a-fA-F]{3}$/.test(trimmed)) {
    return trimmed;
  }
  return fallback;
}

export function formatRelativeTime(isoStr?: string | null): string {
  if (!isoStr) return "";
  try {
    const dt = new Date(isoStr);
    const diffMs = Date.now() - dt.getTime();
    if (Number.isNaN(diffMs)) return isoStr.slice(0, 16);
    const mins = Math.floor(diffMs / 60000);
    if (mins < 1) return "À l'instant";
    if (mins < 60) return `Il y a ${mins} min`;
    const hours = Math.floor(mins / 60);
    if (hours < 24) return `Il y a ${hours} h`;
    const days = Math.floor(hours / 24);
    if (days < 7) return `Il y a ${days} j`;
    return dt.toLocaleDateString("fr-FR", { day: "2-digit", month: "short", year: "numeric" });
  } catch {
    return isoStr.slice(0, 10);
  }
}

export function formatFullDate(isoStr?: string | null): string {
  if (!isoStr) return "";
  try {
    const dt = new Date(isoStr);
    if (Number.isNaN(dt.getTime())) return isoStr;
    return dt.toLocaleString("fr-FR", {
      day: "2-digit",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return isoStr;
  }
}

export function detectTtsLang(text: string, isViewingFrench: boolean): string {
  if (isViewingFrench) return "fr-FR";
  if (/[\u0600-\u06FF]/.test(text)) return "ar-SA";
  if (/[\u1200-\u137F]/.test(text)) return "am-ET";
  if (/\b(the|and|forces|president|minister|attack|security)\b/i.test(text)) return "en-US";
  return "fr-FR";
}

/**
 * Route toute image distante http(s) via le Proxy Média durci OPSEC (`/api/media/proxy`)
 * afin d'éliminer les fuites d'IP publique et les pixels traceurs côté navigateur analyste.
 * Les images déjà sanctuarisées localement (`/media/...`) restent servies directement.
 */
export function getProxiedImageUrl(
  remoteUrl?: string | null,
  localPath?: string | null,
  proxyEnabled = true
): string | null {
  if (localPath && localPath.trim()) {
    return localPath.trim();
  }
  const clean = (remoteUrl || "").trim();
  if (!clean) return null;
  if (!proxyEnabled) return clean;
  if (/^https?:\/\//i.test(clean)) {
    return `/api/media/proxy?url=${encodeURIComponent(clean)}`;
  }
  return clean;
}
