import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Briefcase,
  CheckCircle2,
  Copy,
  ExternalLink,
  FileDown,
  FileSearch,
  FileText,
  GitBranch,
  GitCompareArrows,
  History,
  Languages,
  Link2,
  Loader2,
  Lock,
  MapPin,
  Maximize2,
  Mic,
  Minimize2,
  Printer,
  RefreshCw,
  ScanSearch,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Star,
  Tag,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import type { ArticleContextLinksResponse, DetectedEntity } from "../../types/api";
import {
  ENGINE_META,
  NATO_OPTIONS,
  detectTtsLang,
  formatFullDate,
  formatRelativeTime,
  getCleanArticleUrl,
  getProxiedImageUrl,
  sanitizeHexColor,
} from "../../utils/safe";
import { CitedText } from "../ui/CitedText";
import { ClusterCompareModal } from "./ClusterCompareModal";

/**
 * Surlignage DOM 100 % sûr (aucun innerHTML) : découpe le texte brut en fragments React
 * pour mettre en valeur les entités NER détectées dans le lecteur.
 */
function HighlightedParagraph({
  text,
  entities,
  onClickEntity,
}: {
  text: string;
  entities: DetectedEntity[];
  onClickEntity: (name: string) => void;
}) {
  const parts = useMemo(() => {
    const terms: Array<{ term: string; entity: DetectedEntity }> = [];
    for (const ent of entities) {
      if (ent.matched_alias && ent.matched_alias.length >= 3) {
        terms.push({ term: ent.matched_alias, entity: ent });
      }
      if (ent.name && ent.name.length >= 3 && ent.name !== ent.matched_alias) {
        terms.push({ term: ent.name, entity: ent });
      }
    }
    if (terms.length === 0) return [{ str: text, entity: null as DetectedEntity | null }];
    terms.sort((a, b) => b.term.length - a.term.length);
    const escaped = terms.map((t) => t.term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    const regex = new RegExp(`(${escaped.join("|")})`, "gi");
    const lookup = new Map(terms.map((t) => [t.term.toLowerCase(), t.entity]));

    return text.split(regex).map((chunk) => ({
      str: chunk,
      entity: lookup.get(chunk.toLowerCase()) || null,
    }));
  }, [text, entities]);

  return (
    <p className="text-sm leading-7 text-slate-200 mb-3.5 text-justify">
      {parts.map((p, idx) =>
        p.entity ? (
          <button
            key={idx}
            type="button"
            onClick={() => onClickEntity(p.entity!.name)}
            title={`${p.entity.name} (${p.entity.category}) — Ouvrir la Fiche Cible`}
            className="inline rounded px-1 py-0.2 font-semibold text-white hover:brightness-125 transition"
            style={{
              backgroundColor: `${sanitizeHexColor(p.entity.color)}33`,
              borderBottom: `2px solid ${sanitizeHexColor(p.entity.color)}`,
            }}
          >
            {p.str}
          </button>
        ) : (
          <Fragment key={idx}>{p.str}</Fragment>
        )
      )}
    </p>
  );
}

export function ReaderPane() {
  const selectedArticleId = useDeskStore((s) => s.selectedArticleId);
  const selectArticle = useDeskStore((s) => s.selectArticle);
  const readerFullscreen = useDeskStore((s) => s.readerFullscreen);
  const setReaderFullscreen = useDeskStore((s) => s.setReaderFullscreen);
  const openEntityDossier = useDeskStore((s) => s.openEntityDossier);
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const analystRole = useDeskStore((s) => s.analystRole);
  const chiefPinRequired = useDeskStore((s) => s.chiefPinRequired);
  const autoTranslateEnabled = useDeskStore((s) => s.autoTranslateEnabled);
  const showOriginalByArticle = useDeskStore((s) => s.showOriginalByArticle);
  const toggleArticleOriginal = useDeskStore((s) => s.toggleArticleOriginal);
  const setArticleOriginal = useDeskStore((s) => s.setArticleOriginal);
  const mediaProxyEnabled = useDeskStore((s) => s.mediaProxyEnabled);
  const pushToast = useDeskStore((s) => s.pushToast);

  const queryClient = useQueryClient();

  const [noteText, setNoteText] = useState("");
  const [natoScore, setNatoScore] = useState("");
  const [showTagPicker, setShowTagPicker] = useState(false);
  const [showCasePicker, setShowCasePicker] = useState(false);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [ytLang, setYtLang] = useState("fr");
  const [compareModalOpen, setCompareModalOpen] = useState(false);

  // R2. Mise en Lien & Filiation d'une Dépêche
  const [contextLinksData, setContextLinksData] = useState<ArticleContextLinksResponse | null>(null);
  const [contextLinksLoading, setContextLinksLoading] = useState(false);
  const [contextLinksError, setContextLinksError] = useState<{ status: number; message: string } | null>(null);
  const contextReqSeqRef = useRef(0);

  const showOriginal = selectedArticleId !== null ? Boolean(showOriginalByArticle[selectedArticleId]) : false;

  const articleQuery = useQuery({
    queryKey: ["article", selectedArticleId],
    enabled: selectedArticleId !== null,
    queryFn: ({ signal }) => api.getArticle(selectedArticleId!, true, signal),
  });

  const { data: allTags = [] } = useQuery({
    queryKey: ["tags"],
    queryFn: ({ signal }) => api.getTags(signal),
  });

  const { data: allCases = [] } = useQuery({
    queryKey: ["cases"],
    enabled: showCasePicker,
    queryFn: () => api.getCases(),
  });

  const article = articleQuery.data;

  const translateMut = useMutation({
    mutationFn: (force: boolean = false) => api.translateArticle(selectedArticleId!, force),
    onSuccess: (res) => {
      if (selectedArticleId !== null) setArticleOriginal(selectedArticleId, false);
      queryClient.invalidateQueries({ queryKey: ["article", selectedArticleId] });
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      if (res.status !== "french_native") {
        pushToast("Traduction française (VF) prête.", "success");
      }
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  useEffect(() => {
    if (article) {
      setNoteText(article.analyst_note || "");
      setNatoScore(article.reliability_score || "");
      queryClient.invalidateQueries({ queryKey: ["stats"] });
      queryClient.invalidateQueries({ queryKey: ["folders"] });
      // Auto-traduction à la volée : complète le corps intégral (Passe 2) si non traduit, en échec ou en mode aperçu (title_only)
      if (
        autoTranslateEnabled &&
        article.translation_status !== "completed" &&
        article.translation_status !== "french_native" &&
        !translateMut.isPending
      ) {
        translateMut.mutate(false);
      }
    }
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
      setIsSpeaking(false);
    }
  }, [article?.id]);

  // Vérification passive du cache R2 (0 appel IA automatique) lors du changement de dépêche
  useEffect(() => {
    const seq = ++contextReqSeqRef.current;
    setContextLinksData(null);
    setContextLinksError(null);
    setContextLinksLoading(false);
    setCompareModalOpen(false);

    if (selectedArticleId === null) return;
    let cancelled = false;
    api
      .getAiModuleCache<ArticleContextLinksResponse>("r2_context", `r2_context:${selectedArticleId}`)
      .then((res) => {
        if (cancelled || contextReqSeqRef.current !== seq) return;
        if (res.cached && res.data) {
          setContextLinksData(res.data);
        }
      })
      .catch(() => {
        // Lookup passif silencieux : ne bloque jamais l'ouverture du lecteur
      });

    return () => {
      cancelled = true;
    };
  }, [selectedArticleId]);

  const handleLoadContextLinks = useCallback(
    async (forceRefresh = false) => {
      if (selectedArticleId === null) return;
      const seq = ++contextReqSeqRef.current;
      setContextLinksLoading(true);
      setContextLinksError(null);
      try {
        const res = await api.getArticleContextLinks(selectedArticleId, forceRefresh);
        if (contextReqSeqRef.current !== seq) return;
        setContextLinksData(res);
        if (forceRefresh) {
          pushToast("Liens & Contexte IA actualisés.", "success");
        }
      } catch (err) {
        if (contextReqSeqRef.current !== seq) return;
        if (err instanceof ApiError) {
          setContextLinksError({ status: err.status, message: err.message });
          if (err.status === 503) pushToast(err.message, "warning");
        } else {
          setContextLinksError({
            status: 502,
            message: err instanceof Error ? err.message : "Erreur lors de l'analyse contextuelle IA.",
          });
        }
      } finally {
        if (contextReqSeqRef.current === seq) {
          setContextLinksLoading(false);
        }
      }
    },
    [selectedArticleId, pushToast]
  );

  const bookmarkMut = useMutation({
    mutationFn: () => api.toggleBookmark(selectedArticleId!),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["article", selectedArticleId] });
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      queryClient.invalidateQueries({ queryKey: ["stats"] });
      queryClient.invalidateQueries({ queryKey: ["bulletin"] });
      pushToast(res.message, res.is_bookmarked ? "success" : "info");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const readMut = useMutation({
    mutationFn: (nextRead: boolean) => api.setArticleRead(selectedArticleId!, nextRead),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["article", selectedArticleId] });
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      queryClient.invalidateQueries({ queryKey: ["stats"] });
      pushToast(res.is_read ? "Marqué comme lu." : "Marqué comme non lu.", "info");
    },
  });

  const fulltextMut = useMutation({
    mutationFn: () => api.extractFulltext(selectedArticleId!),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["article", selectedArticleId] });
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      pushToast(res.enriched ? "Texte intégral extrait et enrichi." : "Texte déjà optimal.", "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const saveNoteMut = useMutation({
    mutationFn: () => api.updateNote(selectedArticleId!, { analyst_note: noteText, reliability_score: natoScore }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["article", selectedArticleId] });
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      queryClient.invalidateQueries({ queryKey: ["bulletin"] });
      pushToast("Note SDAT & cotation OTAN enregistrées.", "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const aiAnalyzeMut = useMutation({
    mutationFn: () => api.analyzeArticleAi(selectedArticleId!),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["article", selectedArticleId] });
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      pushToast("Analyse IA SDAT générée.", "success");
    },
    onError: (e: Error) => pushToast(e.message, "warning"),
  });

  const applyAiSuggestionsMut = useMutation({
    mutationFn: () =>
      api.updateBulletinMeta(selectedArticleId!, {
        sdat_rubrique: article?.ai_rubrique_suggested,
        reliability_score: article?.ai_nato_suggested,
      }),
    onSuccess: () => {
      if (article?.ai_nato_suggested) setNatoScore(article.ai_nato_suggested);
      queryClient.invalidateQueries({ queryKey: ["article", selectedArticleId] });
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      pushToast("Suggestions IA appliquées (rubrique + cote OTAN).", "success");
    },
  });

  const toggleTagMut = useMutation({
    mutationFn: ({ tagId, hasTag }: { tagId: number; hasTag: boolean }) =>
      hasTag ? api.removeArticleTag(selectedArticleId!, tagId) : api.addArticleTag(selectedArticleId!, tagId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["article", selectedArticleId] });
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      queryClient.invalidateQueries({ queryKey: ["tags"] });
    },
  });

  const attachCaseMut = useMutation({
    mutationFn: (caseId: number) => api.attachArticleToCase(caseId, selectedArticleId!),
    onSuccess: () => {
      setShowCasePicker(false);
      queryClient.invalidateQueries({ queryKey: ["article", selectedArticleId] });
      queryClient.invalidateQueries({ queryKey: ["cases"] });
      pushToast("Dépêche épinglée au Dossier d'Enquête (protégée de la purge).", "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const workflowMut = useMutation({
    mutationFn: (status: "raw" | "proposed" | "validated" | "rejected") =>
      api.updateArticleWorkflow(selectedArticleId!, status),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["article", selectedArticleId] });
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      queryClient.invalidateQueries({ queryKey: ["bulletin"] });
      queryClient.invalidateQueries({ queryKey: ["stats"] });
      const label =
        res.workflow_status === "validated"
          ? "Validée SDAT par le Chef de Service."
          : res.workflow_status === "proposed"
            ? "Proposée pour la Revue de Presse SDAT."
            : res.workflow_status === "rejected"
              ? "Écartée de la Revue SDAT."
              : "Statut réinitialisé.";
      pushToast(label, res.workflow_status === "rejected" ? "info" : "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const checkImageMut = useMutation({
    mutationFn: () => api.checkArticleImageReuse(selectedArticleId!),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["article", selectedArticleId] });
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      queryClient.invalidateQueries({ queryKey: ["bulletin"] });
      if (res.recycled && res.match) {
        pushToast(
          `Image recyclée détectée (déjà parue sur ${res.match.earliest_source}, écart ${res.match.days_apart} j).`,
          "warning"
        );
      } else if (res.is_generic_logo) {
        pushToast("Empreinte classée comme logo générique de média (aucun recyclage).", "info");
      } else {
        pushToast("Image vérifiée (dHash 64-bit) : aucune réutilisation ancienne (>= 7 j) détectée.", "success");
      }
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const markGenericMut = useMutation({
    mutationFn: (fingerprintId: number) => api.markFingerprintGeneric(fingerprintId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["article", selectedArticleId] });
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      queryClient.invalidateQueries({ queryKey: ["bulletin"] });
      pushToast("Empreinte marquée comme logo générique : alerte levée définitivement.", "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const transcribeYtMut = useMutation({
    mutationFn: (language: string) => api.transcribeYoutubeArticle(selectedArticleId!, language),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["article", selectedArticleId] });
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      queryClient.invalidateQueries({ queryKey: ["audio-jobs"] });
      if (res.already_captioned) {
        pushToast(res.message || "Sous-titres YouTube déjà présents.", "info");
      } else {
        pushToast(`Transcription audio Whisper CPU terminée (${res.duration_sec ?? 0}s).`, "success");
      }
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const exifInspectMut = useMutation({
    mutationFn: () => api.inspectArticleExif(selectedArticleId!),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["article", selectedArticleId] });
      pushToast(
        res.anomalies.length > 0
          ? `Analyse EXIF : ${res.anomalies.length} point(s) d'attention détecté(s).`
          : res.has_exif
            ? `EXIF extrait (${res.exif_tag_count} champ(s)), aucune anomalie.`
            : "Aucune métadonnée EXIF présente (nettoyée par le média).",
        res.anomalies.length > 0 ? "warning" : "info"
      );
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const sealEvidenceMut = useMutation({
    mutationFn: () =>
      api.sealArticleEvidence(selectedArticleId!, {
        case_id: article?.cases?.[0]?.id ?? null,
        note: noteText.trim().slice(0, 300),
      }),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["article", selectedArticleId] });
      queryClient.invalidateQueries({ queryKey: ["evidence-seals"] });
      queryClient.invalidateQueries({ queryKey: ["cyber-summary"] });
      queryClient.invalidateQueries({ queryKey: ["case-detail"] });
      pushToast(`Preuve scellée (${res.seal_code}) · SHA-256 : ${res.bundle_sha256.slice(0, 14)}…`, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const isViewingFrench = !showOriginal && Boolean(article?.title_fr || article?.content_fr);
  const displayTitle = isViewingFrench ? article?.title_fr || article?.title || "" : article?.title || "";
  const displayBody = isViewingFrench
    ? article?.content_fr || article?.content_clean || article?.summary || ""
    : article?.content_clean || article?.summary || "";
  const paragraphs = displayBody
    .split(/\n+/)
    .map((p) => p.trim())
    .filter(Boolean);
  const safeHref = getCleanArticleUrl(article?.original_resolved_url || article?.url);
  const imgSrc = getProxiedImageUrl(article?.image_url, article?.local_image_path, mediaProxyEnabled);

  const handleToggleTts = () => {
    if (!("speechSynthesis" in window)) {
      pushToast("Synthèse vocale non supportée par ce navigateur.", "warning");
      return;
    }
    if (isSpeaking) {
      window.speechSynthesis.cancel();
      setIsSpeaking(false);
      return;
    }
    const spokenText = `${displayTitle}. ${displayBody}`.trim();
    if (!spokenText) return;
    const utt = new SpeechSynthesisUtterance(spokenText);
    utt.lang = detectTtsLang(spokenText, isViewingFrench);
    utt.onend = () => setIsSpeaking(false);
    utt.onerror = () => setIsSpeaking(false);
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utt);
    setIsSpeaking(true);
  };

  const handleCopyFlash = async () => {
    if (!article) return;
    const lines = [
      `⚡ FLASH RENSEIGNEMENT SDAT`,
      `${displayTitle}`,
      `Source : ${article.source_name} (${formatFullDate(article.published_at)})`,
      article.reliability_score ? `Cotation OTAN : ${article.reliability_score}` : "",
      article.analyst_note ? `Note analyste : ${article.analyst_note}` : "",
      `Lien : ${safeHref}`,
    ].filter(Boolean);
    await navigator.clipboard.writeText(lines.join("\n"));
    pushToast("Fiche Flash copiée dans le presse-papiers.", "success");
  };

  useEffect(() => {
    if (selectedArticleId === null) return;
    const onReaderAction = (ev: Event) => {
      const action = (ev as CustomEvent<string>).detail;
      if (action === "toggle-lang") {
        if (!article?.title_fr && article?.translation_status !== "french_native") {
          translateMut.mutate(false);
        } else if (article?.translation_status === "completed" || article?.translation_status === "title_only") {
          toggleArticleOriginal(selectedArticleId);
        }
      } else if (action === "extract-fulltext") {
        fulltextMut.mutate();
      } else if (action === "toggle-tags") {
        setShowTagPicker((v) => !v);
      } else if (action === "copy-flash") {
        void handleCopyFlash();
      }
    };
    window.addEventListener("openveille:reader-action", onReaderAction);
    return () => window.removeEventListener("openveille:reader-action", onReaderAction);
  }, [selectedArticleId, article?.id, article?.title_fr, displayTitle, safeHref]);

  if (selectedArticleId === null) return null;

  const containerClass = readerFullscreen
    ? "fixed inset-0 z-50 bg-[#14181d] flex flex-col"
    : "fixed inset-0 z-40 lg:static lg:z-auto w-full lg:w-[46%] xl:w-[44%] shrink-0 border-l border-[#252a31] bg-[#14181d] flex flex-col overflow-hidden";

  return (
    <aside aria-label="Volet de lecture détaillé" className={containerClass}>
      {/* Barre d'outils lecteur */}
      <div className="border-b border-[#252a31] bg-[#1c2127] px-3 py-1.5 flex flex-wrap items-center justify-between gap-1.5">
        <div className="flex flex-wrap items-center gap-1">
          <button
            type="button"
            onClick={() => bookmarkMut.mutate()}
            disabled={bookmarkMut.isPending}
            title={
              article?.is_bookmarked
                ? "Retirer de la Revue SDAT (s)"
                : "Retenir pour la Revue SDAT (s)"
            }
            aria-pressed={Boolean(article?.is_bookmarked)}
            className={`inline-flex items-center gap-1.5 rounded-[4px] border px-2.5 py-1 text-xs font-medium transition-colors disabled:opacity-60 ${
              article?.is_bookmarked && (!chiefPinRequired || article?.workflow_status === "validated")
                ? "border-[#238551]/60 bg-[#14291f] text-[#72ca9b]"
                : article?.is_bookmarked
                  ? "border-[#c87619]/60 bg-[#2e2011] text-[#fbb360]"
                  : "border-[#2f343c] bg-[#14181d] text-[#dce0e5] hover:bg-[#252a31]"
            }`}
          >
            <Star
              className={`h-3.5 w-3.5 ${
                article?.is_bookmarked && (!chiefPinRequired || article?.workflow_status === "validated")
                  ? "fill-[#43bf7b] text-[#43bf7b]"
                  : article?.is_bookmarked
                    ? "fill-[#ec9a3c] text-[#ec9a3c]"
                    : "text-[#8f99a8]"
              }`}
              aria-hidden="true"
            />
            <span className="hidden sm:inline">
              {!article?.is_bookmarked
                ? "Retenir · Revue"
                : !chiefPinRequired
                  ? "Dans la Revue"
                  : article?.workflow_status === "validated"
                    ? "Revue · Validée"
                    : "Proposée · Revue"}
            </span>
          </button>

          <button
            type="button"
            onClick={() => readMut.mutate(!article?.is_read)}
            title="Basculer Lu / Non lu (m)"
            className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
          >
            <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
          </button>

          <div className="relative">
            <button
              type="button"
              onClick={() => setShowTagPicker((v) => !v)}
              title="Attribuer un tag (t)"
              aria-expanded={showTagPicker}
              className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
            >
              <Tag className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
            {showTagPicker && article && (
              <div className="absolute left-0 top-full mt-1 z-30 w-52 rounded-xl border border-slate-700 bg-slate-900 p-2 shadow-2xl space-y-1">
                {allTags.map((tg) => {
                  const active = article.tags.some((t) => t.id === tg.id);
                  return (
                    <button
                      key={tg.id}
                      type="button"
                      onClick={() => toggleTagMut.mutate({ tagId: tg.id, hasTag: active })}
                      className={`w-full flex items-center justify-between rounded-lg px-2 py-1 text-xs ${
                        active ? "bg-sky-500/20 text-sky-200 font-semibold" : "text-slate-300 hover:bg-slate-800"
                      }`}
                    >
                      <span className="flex items-center gap-1.5">
                        <span className="h-2 w-2 rounded-full" style={{ backgroundColor: sanitizeHexColor(tg.color) }} />
                        #{tg.name}
                      </span>
                      {active && <span>✓</span>}
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          {article?.translation_status === "french_native" ? (
            <span
              title="Dépêche rédigée nativement en français"
              className="inline-flex items-center gap-1 rounded-lg border border-slate-800 bg-slate-900 px-2 py-1 text-[11px] font-semibold text-slate-400"
            >
              <Languages className="h-3.5 w-3.5" aria-hidden="true" />
              <span>FR natif</span>
            </span>
          ) : (article?.translation_status === "completed" || article?.translation_status === "title_only") && article.title_fr ? (
            <div className="inline-flex items-center gap-0.5">
              <button
                type="button"
                onClick={() => toggleArticleOriginal(selectedArticleId)}
                title={showOriginal ? "Revenir à la traduction française (f)" : "Afficher la langue originale (f)"}
                className={`inline-flex items-center gap-1 rounded-l-lg border px-2 py-1.5 text-xs font-semibold transition-colors ${
                  showOriginal
                    ? "border-sky-500/40 bg-sky-500/20 text-sky-200 hover:bg-sky-500/30"
                    : "border-emerald-500/40 bg-emerald-500/15 text-emerald-200 hover:bg-emerald-500/25"
                }`}
              >
                <Languages className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{showOriginal ? "Voir VF" : "Voir VO"}</span>
              </button>
              <button
                type="button"
                onClick={() => translateMut.mutate(true)}
                disabled={translateMut.isPending}
                title="Forcer une nouvelle traduction française"
                aria-label="Forcer une nouvelle traduction française"
                className="inline-flex items-center rounded-r-lg border border-l-0 border-slate-700 bg-slate-900 px-1.5 py-1.5 text-xs text-slate-300 hover:bg-slate-800 hover:text-white disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${translateMut.isPending ? "animate-spin text-sky-400" : ""}`} aria-hidden="true" />
              </button>
            </div>
          ) : (
            <button
              type="button"
              onClick={() => translateMut.mutate(false)}
              disabled={translateMut.isPending}
              title="Traduire cette dépêche en français (f)"
              className="inline-flex items-center gap-1 rounded-lg border border-sky-500/50 bg-sky-600/25 px-2.5 py-1.5 text-xs font-semibold text-sky-100 hover:bg-sky-600/40 disabled:opacity-60 transition-colors"
            >
              {translateMut.isPending ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
              ) : (
                <Languages className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              <span>{translateMut.isPending ? "Traduction..." : "Traduire en FR"}</span>
            </button>
          )}

          <button
            type="button"
            onClick={() => fulltextMut.mutate()}
            disabled={fulltextMut.isPending}
            title="Extraire le texte intégral + traduire (e)"
            className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs text-slate-300 hover:bg-slate-800 disabled:opacity-50"
          >
            <FileDown className="h-3.5 w-3.5" aria-hidden="true" />
          </button>

          <button
            type="button"
            onClick={() => aiAnalyzeMut.mutate()}
            disabled={aiAnalyzeMut.isPending}
            title="Analyser cette dépêche avec le moteur IA hybride"
            className="inline-flex items-center gap-1 rounded-lg border border-violet-500/40 bg-violet-500/15 px-2 py-1.5 text-xs font-semibold text-violet-200 hover:bg-violet-500/25 disabled:opacity-50"
          >
            <Sparkles className={`h-3.5 w-3.5 ${aiAnalyzeMut.isPending ? "animate-spin" : ""}`} aria-hidden="true" />
            <span className="hidden sm:inline">IA</span>
          </button>

          <button
            type="button"
            onClick={() => void handleLoadContextLinks(false)}
            disabled={contextLinksLoading || !article}
            title="Croiser avec les 8–10 dépêches proches et les Dossiers ouverts (R2)"
            className="inline-flex items-center gap-1 rounded-[4px] border border-[#4c90f0]/50 bg-[#162436] px-2 py-1.5 text-xs font-semibold text-[#8abbff] hover:border-[#4c90f0] hover:bg-[#1e334d] hover:text-white disabled:opacity-50 transition-colors"
          >
            {contextLinksLoading ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <GitBranch className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            <span className="hidden sm:inline">Liens &amp; Contexte IA</span>
          </button>

          <button
            type="button"
            onClick={handleToggleTts}
            title={isSpeaking ? "Arrêter la lecture vocale" : "Écouter la dépêche (langue active)"}
            className={`inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs ${
              isSpeaking ? "bg-emerald-500/20 text-emerald-300" : "text-slate-300 hover:bg-slate-800"
            }`}
          >
            {isSpeaking ? <VolumeX className="h-3.5 w-3.5" aria-hidden="true" /> : <Volume2 className="h-3.5 w-3.5" aria-hidden="true" />}
          </button>

          <button
            type="button"
            onClick={handleCopyFlash}
            title="Copier Fiche Flash (c)"
            className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
          >
            <Copy className="h-3.5 w-3.5" aria-hidden="true" />
          </button>

          <a
            href={`/api/articles/${selectedArticleId}/fiche`}
            target="_blank"
            rel="noopener noreferrer"
            title="Ouvrir la Fiche d'Incident A4 officielle (p)"
            className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
          >
            <Printer className="h-3.5 w-3.5" aria-hidden="true" />
          </a>

          {safeHref !== "#" && (
            <a
              href={safeHref}
              target="_blank"
              rel="noopener noreferrer"
              title="Ouvrir l'article original (v)"
              className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
            >
              <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
            </a>
          )}
        </div>

        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => setReaderFullscreen(!readerFullscreen)}
            aria-label={readerFullscreen ? "Quitter le mode Zen" : "Mode Zen plein écran"}
            title="Mode Zen plein écran (z)"
            className="rounded-lg p-1.5 text-slate-300 hover:bg-slate-800"
          >
            {readerFullscreen ? <Minimize2 className="h-4 w-4" aria-hidden="true" /> : <Maximize2 className="h-4 w-4" aria-hidden="true" />}
          </button>
          <button
            type="button"
            onClick={() => selectArticle(null)}
            aria-label="Fermer le volet de lecture"
            title="Fermer (Échap)"
            className="rounded-lg p-1.5 text-slate-300 hover:bg-slate-800 hover:text-white"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      </div>

      {/* Contenu */}
      <div className="flex-1 overflow-y-auto px-5 py-5 max-w-4xl mx-auto w-full">
        {articleQuery.isLoading || !article ? (
          <div className="space-y-3 animate-pulse">
            <div className="h-6 w-3/4 rounded bg-slate-800" />
            <div className="h-44 rounded-xl bg-slate-800/70" />
            <div className="h-24 rounded bg-slate-800/60" />
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2 text-xs text-slate-400 mb-2">
              <span className="font-semibold text-sky-300">{article.source_name}</span>
              <span>•</span>
              <span>{formatFullDate(article.published_at)}</span>
              <span>•</span>
              <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[11px] text-slate-200">
                {ENGINE_META[article.engine]?.label || article.engine}
              </span>
              {safeHref !== "#" && (
                <>
                  <span>•</span>
                  <a
                    href={safeHref}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 font-medium text-sky-300 hover:text-sky-200 hover:underline underline-offset-2"
                  >
                    <span>Article original</span>
                    <ExternalLink className="h-3 w-3 shrink-0" aria-hidden="true" />
                  </a>
                </>
              )}
            </div>

            <h2 className="text-lg font-semibold text-white leading-snug mb-3">
              {safeHref !== "#" ? (
                <a
                  href={safeHref}
                  target="_blank"
                  rel="noopener noreferrer"
                  title="Ouvrir l'article original dans un nouvel onglet (v)"
                  className="group inline hover:text-sky-300 hover:underline underline-offset-4 decoration-sky-400/70 transition-colors"
                >
                  <span>{displayTitle}</span>
                  <ExternalLink
                    className="inline-block ml-1.5 mb-0.5 h-4 w-4 text-slate-400 group-hover:text-sky-300 align-middle"
                    aria-hidden="true"
                  />
                </a>
              ) : (
                displayTitle
              )}
            </h2>

            {/* Bannière d'état de traduction FR / VO */}
            {(article.translation_status === "completed" || article.translation_status === "title_only") && article.title_fr && (
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-emerald-500/25 bg-emerald-950/20 px-3 py-1.5 text-[11px]">
                <span className="inline-flex items-center gap-1.5 text-emerald-200">
                  <Languages className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  {showOriginal
                    ? "Affichage de la langue originale (VO)."
                    : "Traduction automatique en français (VF) activée."}
                </span>
                <button
                  type="button"
                  onClick={() => toggleArticleOriginal(article.id)}
                  className="font-semibold text-sky-300 hover:text-sky-200 underline underline-offset-2"
                >
                  {showOriginal ? "Revenir à la traduction française (VF)" : "Afficher le texte original (VO)"}
                </button>
              </div>
            )}

            {/* Tags & Entités cliquables */}
            {(article.tags.length > 0 || article.entities.length > 0) && (
              <div className="flex flex-wrap items-center gap-1.5 mb-4">
                {article.tags.map((t) => (
                  <span
                    key={t.id}
                    className="rounded-full px-2.5 py-0.5 text-[11px] font-semibold text-white"
                    style={{ backgroundColor: sanitizeHexColor(t.color) }}
                  >
                    #{t.name}
                  </span>
                ))}
                {article.entities.map((ent) => (
                  <button
                    key={ent.name}
                    type="button"
                    onClick={() => openEntityDossier(ent.name)}
                    className="rounded-full border border-slate-700 bg-slate-900 px-2.5 py-0.5 text-[11px] font-medium text-slate-200 hover:border-sky-500 hover:text-sky-200"
                  >
                    {ent.name} <span className="text-slate-400">({ent.category})</span>
                  </button>
                ))}
                {(article.geo_mentions || []).slice(0, 4).map((g) => (
                  <button
                    key={g.name}
                    type="button"
                    onClick={() => setActiveSection("map")}
                    title={`Voir ${g.name} sur la Carte Tactique`}
                    className="inline-flex items-center gap-1 rounded-full border border-emerald-500/35 bg-emerald-950/30 px-2.5 py-0.5 text-[11px] font-medium text-emerald-200 hover:bg-emerald-900/40"
                  >
                    <MapPin className="h-3 w-3 shrink-0" aria-hidden="true" />
                    {g.name}
                  </button>
                ))}
              </div>
            )}

            {/* Barre Circuit SDAT (100 % synchronisée avec le bouton unique Revue + actions Preuve / Dossier) */}
            <div className="mb-4 rounded-[4px] border border-[#2f343c] bg-[#1c2127] p-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                <span className="font-medium text-[#8f99a8] uppercase tracking-wider">Revue SDAT :</span>
                {!chiefPinRequired ? (
                  article.is_bookmarked ? (
                    <span className="inline-flex items-center gap-1 rounded-[3px] bg-[#14291f] border border-[#238551]/60 px-2 py-0.5 font-medium text-[#72ca9b]">
                      <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                      Retenue pour la Revue ({article.validated_by || article.proposed_by || "Admin SDAT"})
                    </span>
                  ) : (
                    <span className="text-[#8f99a8]">Non retenue</span>
                  )
                ) : article.workflow_status === "validated" ? (
                  <span className="inline-flex items-center gap-1 rounded-[3px] bg-[#14291f] border border-[#238551]/60 px-2 py-0.5 font-medium text-[#72ca9b]">
                    <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                    Validé par {article.validated_by || "Chef de Service"}
                  </span>
                ) : article.workflow_status === "proposed" || article.is_bookmarked ? (
                  <span className="rounded-[3px] bg-[#2e2011] border border-[#c87619]/60 px-2 py-0.5 font-medium text-[#fbb360]">
                    Proposé à la Revue ({article.proposed_by || "Analyste SDAT"})
                  </span>
                ) : article.workflow_status === "rejected" ? (
                  <span className="rounded-[3px] bg-[#2e1618] border border-[#cd4246]/60 px-2 py-0.5 font-medium text-[#fa999c]">
                    Écarté ({article.validated_by || "Chef"})
                  </span>
                ) : (
                  <span className="text-[#8f99a8]">En attente de triage</span>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-1.5">
                {chiefPinRequired && analystRole === "chief" && article.workflow_status !== "validated" && (
                  <button
                    type="button"
                    onClick={() => workflowMut.mutate("validated")}
                    disabled={workflowMut.isPending}
                    className="rounded-[4px] bg-[#238551] px-2.5 py-1 text-[11px] font-medium text-white hover:bg-[#32a467]"
                  >
                    Valider SDAT
                  </button>
                )}
                {chiefPinRequired && analystRole === "chief" && article.workflow_status !== "rejected" && (
                  <button
                    type="button"
                    onClick={() => workflowMut.mutate("rejected")}
                    disabled={workflowMut.isPending}
                    className="rounded-[4px] border border-[#cd4246]/50 bg-[#2e1618] px-2.5 py-1 text-[11px] font-medium text-[#fa999c] hover:bg-[#451d20]"
                  >
                    Écarter
                  </button>
                )}

                <button
                  type="button"
                  disabled={sealEvidenceMut.isPending}
                  onClick={() => sealEvidenceMut.mutate()}
                  title="Sceller cryptographiquement cette dépêche en preuve SHA-256 (protégée de la purge + certificat A4)"
                  className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-950/35 px-2.5 py-1 text-[11px] font-semibold text-emerald-200 hover:bg-emerald-900/45 disabled:opacity-50"
                >
                  {sealEvidenceMut.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                  ) : (
                    <Lock className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                  )}
                  <span>Sceller preuve</span>
                </button>

                <div className="relative">
                  <button
                    type="button"
                    onClick={() => setShowCasePicker((v) => !v)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] font-semibold text-slate-200 hover:bg-slate-800"
                  >
                    <Briefcase className="h-3.5 w-3.5 text-sky-400" aria-hidden="true" />
                    <span>Dossier{(article.cases?.length || 0) > 0 ? ` (${article.cases!.length})` : ""}</span>
                  </button>
                  {showCasePicker && (
                    <div className="absolute right-0 top-full mt-1 z-30 w-60 rounded-xl border border-slate-700 bg-slate-900 p-2 shadow-2xl space-y-1">
                      <div className="text-[10px] font-bold uppercase text-slate-400 px-2 py-1">
                        Épingler dans un dossier d&apos;enquête
                      </div>
                      {allCases.length === 0 ? (
                        <button
                          type="button"
                          onClick={() => {
                            setShowCasePicker(false);
                            setActiveSection("cases");
                          }}
                          className="w-full rounded-lg bg-sky-600/20 px-2 py-1.5 text-left text-xs text-sky-200 hover:bg-sky-600/30"
                        >
                          + Créer un dossier dans l&apos;onglet Dossiers
                        </button>
                      ) : (
                        allCases.map((c) => {
                          const linked = (article.cases || []).some((ac) => ac.id === c.id);
                          return (
                            <button
                              key={c.id}
                              type="button"
                              onClick={() => attachCaseMut.mutate(c.id)}
                              className={`w-full flex items-center justify-between rounded-lg px-2 py-1.5 text-left text-xs ${
                                linked ? "bg-emerald-500/20 text-emerald-200 font-semibold" : "text-slate-200 hover:bg-slate-800"
                              }`}
                            >
                              <span className="truncate">{c.code_ref} — {c.title}</span>
                              {linked && <span>✓</span>}
                            </button>
                          );
                        })
                      )}
                    </div>
                  )}
                </div>
              </div>
            </div>

            {/* Scellés probatoires SHA-256 rattachés à cette dépêche */}
            {article.evidence_seals && article.evidence_seals.length > 0 && (
              <div className="mb-4 rounded-xl border border-emerald-500/35 bg-emerald-950/20 p-3 space-y-1.5">
                <div className="text-[11px] font-bold uppercase tracking-wider text-emerald-300 flex items-center gap-1.5">
                  <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                  Preuve(s) Scellée(s) SHA-256 ({article.evidence_seals.length})
                </div>
                <div className="flex flex-wrap gap-2">
                  {article.evidence_seals.map((seal) => (
                    <a
                      key={seal.id}
                      href={`/api/evidence/${seal.id}/certificate`}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-slate-950/80 px-2.5 py-1 text-[11px] text-emerald-200 hover:bg-emerald-900/35"
                    >
                      <span className="font-mono font-bold">{seal.seal_code}</span>
                      <span className="font-mono text-[10px] text-slate-400">{seal.bundle_sha256.slice(0, 12)}…</span>
                      <Printer className="h-3 w-3" aria-hidden="true" />
                    </a>
                  ))}
                </div>
              </div>
            )}

            {/* Indicateurs techniques Cyber (IOC défangés) */}
            {article.iocs && article.iocs.length > 0 && (
              <div className="mb-4 rounded-xl border border-cyan-500/35 bg-cyan-950/20 p-3 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[11px] font-bold uppercase tracking-wider text-cyan-300">
                    IOC Cyber Détectés ({article.iocs.length} — défangés)
                  </span>
                  <button
                    type="button"
                    onClick={() => setActiveSection("cyber")}
                    className="text-[10px] font-semibold text-cyan-300 hover:underline"
                  >
                    Ouvrir console Cyber →
                  </button>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {article.iocs.slice(0, 14).map((ioc) => (
                    <button
                      key={ioc.id}
                      type="button"
                      onClick={() => {
                        void navigator.clipboard?.writeText(ioc.value_defanged);
                        pushToast(`IOC défangé copié : ${ioc.value_defanged}`, "info");
                      }}
                      title="Cliquer pour copier l'indicateur défangé"
                      className="inline-flex items-center gap-1 rounded-md border border-cyan-500/35 bg-slate-950/90 px-2 py-0.5 font-mono text-[10px] text-cyan-200 hover:bg-cyan-950/60"
                    >
                      <span className="uppercase text-[9px] text-cyan-400 font-bold">{ioc.ioc_type}</span>
                      <span>{ioc.value_defanged}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            {/* Encart Analyse IA SDAT */}
            {article.ai_summary && (
              <div className="mb-4 rounded-xl border border-violet-500/35 bg-violet-950/25 p-3.5">
                <div className="flex items-center justify-between gap-2 mb-2">
                  <span className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-violet-300">
                    <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                    Synthèse Assistée IA SDAT
                  </span>
                  {(article.ai_rubrique_suggested || article.ai_nato_suggested) && (
                    <button
                      type="button"
                      onClick={() => applyAiSuggestionsMut.mutate()}
                      className="rounded-md bg-violet-600/80 px-2 py-0.5 text-[11px] font-semibold text-white hover:bg-violet-500"
                    >
                      Appliquer suggestions ({article.ai_nato_suggested || "Rubrique"})
                    </button>
                  )}
                </div>
                <div className="text-xs text-slate-200 whitespace-pre-line leading-relaxed">{article.ai_summary}</div>
              </div>
            )}

            {/* R2 : Encart Structuré Blueprint « Liens & Contexte IA » */}
            {(contextLinksLoading || contextLinksError || contextLinksData) && (
              <section
                aria-label="Liens et contexte IA"
                className="mb-4 rounded-[4px] border border-[#4c90f0]/45 bg-[#16202c] p-3.5 space-y-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#252a31] pb-2">
                  <div className="flex items-center gap-2">
                    <GitBranch className="h-4 w-4 text-[#4c90f0]" aria-hidden="true" />
                    <h3 className="text-xs font-bold uppercase tracking-wider text-[#8abbff]">
                      Liens &amp; Contexte IA (Filiation &amp; Dossiers)
                    </h3>
                  </div>
                  <div className="flex items-center gap-2">
                    {contextLinksData && (
                      <>
                        <span
                          className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${
                            contextLinksData.cached
                              ? "border-emerald-700/50 bg-emerald-950/50 text-emerald-300"
                              : "border-[#4c90f0]/40 bg-[#162436] text-[#8abbff]"
                          }`}
                        >
                          {contextLinksData.cached ? "Cache" : "Analyse IA"}
                        </span>
                        {contextLinksData.cached_at && (
                          <span className="text-[10px] text-slate-400 ov-tabular">
                            {formatRelativeTime(contextLinksData.cached_at)}
                          </span>
                        )}
                      </>
                    )}
                    <button
                      type="button"
                      disabled={contextLinksLoading}
                      onClick={() => void handleLoadContextLinks(true)}
                      title="Recalculer les liens contextuels via l'IA"
                      className="inline-flex items-center gap-1 rounded-[4px] border border-[#2f343c] bg-[#1c2127] px-2 py-1 text-[11px] font-semibold text-slate-200 hover:border-[#4c90f0] hover:text-white disabled:opacity-50"
                    >
                      <RefreshCw className={`h-3 w-3 ${contextLinksLoading ? "animate-spin" : ""}`} aria-hidden="true" />
                      <span>Actualiser</span>
                    </button>
                  </div>
                </div>

                {contextLinksLoading && !contextLinksData && (
                  <div className="space-y-2 py-1" aria-busy="true">
                    <div className="flex items-center gap-2 text-xs text-[#8abbff]">
                      <Loader2 className="h-3.5 w-3.5 animate-spin text-[#4c90f0]" aria-hidden="true" />
                      <span>Croisement avec les dépêches proches en base et les Dossiers ouverts…</span>
                    </div>
                    <div className="h-12 animate-pulse rounded bg-[#111418] border border-[#252a31]" />
                    <div className="h-20 animate-pulse rounded bg-[#111418] border border-[#252a31]" />
                  </div>
                )}

                {contextLinksError && (
                  <div
                    role="alert"
                    className={`rounded-[4px] border p-3 flex items-start justify-between gap-2.5 ${
                      contextLinksError.status === 503
                        ? "border-amber-600/50 bg-amber-950/40 text-amber-100"
                        : "border-rose-600/50 bg-rose-950/40 text-rose-100"
                    }`}
                  >
                    <div className="flex items-start gap-2 min-w-0">
                      <ShieldAlert className="h-4 w-4 shrink-0 text-amber-400 mt-0.5" aria-hidden="true" />
                      <div className="space-y-0.5 text-xs">
                        <p className="font-bold">
                          {contextLinksError.status === 503
                            ? "Fournisseur IA désactivé ou indisponible (503)"
                            : `Erreur d'analyse contextuelle (${contextLinksError.status})`}
                        </p>
                        <p className="opacity-90">{contextLinksError.message}</p>
                      </div>
                    </div>
                    <button
                      type="button"
                      disabled={contextLinksLoading}
                      onClick={() => void handleLoadContextLinks(false)}
                      className="shrink-0 inline-flex items-center gap-1 rounded-[4px] border border-slate-600 bg-[#1c2127] px-2 py-1 text-[11px] font-semibold text-slate-100 hover:border-[#4c90f0]"
                    >
                      <RefreshCw className="h-3 w-3" aria-hidden="true" />
                      Réessayer
                    </button>
                  </div>
                )}

                {contextLinksData && (
                  <div className="space-y-3">
                    {/* Synthèse de filiation */}
                    <div className="rounded-[4px] border border-[#2f343c] bg-[#111418] p-3 space-y-1">
                      <div className="text-[10px] font-bold uppercase tracking-wider text-[#8abbff]">
                        Synthèse de filiation
                      </div>
                      <p className="text-xs leading-6 text-slate-100">
                        <CitedText text={contextLinksData.synthese_filiation} onSelectArticle={selectArticle} />
                      </p>
                    </div>

                    {/* Dossier d'enquête suggéré */}
                    {contextLinksData.dossier_suggere && (
                      <div className="rounded-[4px] border border-[#238551]/60 bg-[#14291f]/75 p-3 flex flex-wrap items-center justify-between gap-2.5">
                        <div className="space-y-0.5 min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-bold text-[#72ca9b]">
                            <Briefcase className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                            <span>Dossier d&apos;enquête suggéré :</span>
                            {contextLinksData.dossier_suggere.code_ref.trim() && (
                              <span className="font-mono rounded border border-[#238551]/50 bg-[#111418] px-1.5 py-0.5 text-[10px] text-emerald-200">
                                {contextLinksData.dossier_suggere.code_ref}
                              </span>
                            )}
                            <span className="text-slate-100 truncate">{contextLinksData.dossier_suggere.title}</span>
                          </div>
                          <p className="text-xs text-emerald-100/90 leading-relaxed">
                            {contextLinksData.dossier_suggere.raison}
                          </p>
                        </div>
                        {contextLinksData.dossier_suggere.case_id !== null && (
                          (() => {
                            const suggestedCaseId = contextLinksData.dossier_suggere.case_id;
                            const alreadyAttached = (article.cases || []).some((c) => c.id === suggestedCaseId);
                            return (
                              <button
                                type="button"
                                disabled={attachCaseMut.isPending || alreadyAttached}
                                onClick={() => attachCaseMut.mutate(suggestedCaseId)}
                                className={`shrink-0 inline-flex items-center gap-1.5 rounded-[4px] px-2.5 py-1.5 text-xs font-semibold transition-colors ${
                                  alreadyAttached
                                    ? "border border-[#238551]/60 bg-[#111418] text-[#72ca9b]"
                                    : "bg-[#238551] text-white hover:bg-[#32a467] disabled:opacity-50"
                                }`}
                              >
                                <Briefcase className="h-3.5 w-3.5" aria-hidden="true" />
                                <span>
                                  {alreadyAttached
                                    ? `Rattaché à ${contextLinksData.dossier_suggere.code_ref}`
                                    : `Rattacher à ${contextLinksData.dossier_suggere.code_ref}`}
                                </span>
                              </button>
                            );
                          })()
                        )}
                      </div>
                    )}

                    {/* 3 blocs structurés : Liens causaux, Contradictions, Évolution */}
                    <div className="grid grid-cols-1 gap-2.5">
                      {[
                        {
                          title: "Liens causaux",
                          items: contextLinksData.liens_causaux,
                          emptyText: "Aucun lien causal direct identifié.",
                          accentClass: "text-[#8abbff]",
                          icon: GitBranch,
                        },
                        {
                          title: "Contradictions entre sources",
                          items: contextLinksData.contradictions_sources,
                          emptyText: "Aucune contradiction factuelle relevée avec les dépêches proches.",
                          accentClass: "text-amber-300",
                          icon: AlertTriangle,
                        },
                        {
                          title: "Évolution vs jours précédents",
                          items: contextLinksData.evolution_precedents_jours,
                          emptyText: "Aucune évolution notable par rapport aux jours précédents.",
                          accentClass: "text-emerald-300",
                          icon: History,
                        },
                      ].map((group) => {
                        const GroupIcon = group.icon;
                        return (
                          <div
                            key={group.title}
                            className="rounded-[4px] border border-[#2f343c] bg-[#111418] p-3 space-y-2"
                          >
                            <div className={`flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider ${group.accentClass}`}>
                              <GroupIcon className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>
                                {group.title} ({group.items.length})
                              </span>
                            </div>
                            {group.items.length === 0 ? (
                              <p className="text-xs text-slate-400">{group.emptyText}</p>
                            ) : (
                              <ul className="space-y-2">
                                {group.items.map((item, idx) => (
                                  <li
                                    key={idx}
                                    className="rounded-[4px] border border-[#252a31] bg-[#1c2127] p-2.5 space-y-1"
                                  >
                                    <div className="text-xs font-semibold text-slate-100">{item.titre}</div>
                                    <p className="text-xs leading-5 text-slate-300">
                                      <CitedText text={item.detail} onSelectArticle={selectArticle} />
                                    </p>
                                    {item.article_ids.length > 0 && (
                                      <div className="flex flex-wrap gap-1 pt-0.5">
                                        {item.article_ids.map((refId) => (
                                          <button
                                            key={refId}
                                            type="button"
                                            onClick={() => selectArticle(refId)}
                                            className="rounded-[3px] border border-[#4c90f0]/45 bg-[#4c90f0]/15 px-1.5 py-0.5 font-mono ov-tabular text-[10px] font-semibold text-[#8abbff] hover:border-[#4c90f0] hover:bg-[#4c90f0]/30 hover:text-white transition-colors"
                                          >
                                            #{refId}
                                          </button>
                                        ))}
                                      </div>
                                    )}
                                  </li>
                                ))}
                              </ul>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}
              </section>
            )}

            {/* Encart Note Analyste & Cotation OTAN unifiée */}
            <div className="mb-4 rounded-xl border border-amber-500/30 bg-amber-950/15 p-3.5 space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-amber-300">
                  <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                  Qualification &amp; Note SDAT
                </span>
                <div className="flex flex-wrap items-center gap-2">
                  {article.source_reliability_grade && !natoScore && (
                    <button
                      type="button"
                      onClick={() => setNatoScore(`${article.source_reliability_grade}2`)}
                      className="rounded-md border border-blue-500/40 bg-blue-500/15 px-2 py-0.5 text-[10px] font-bold text-blue-200 hover:bg-blue-500/25"
                    >
                      Source {article.source_reliability_grade} → Suggérer {article.source_reliability_grade}2
                    </button>
                  )}
                  <label htmlFor="reader-nato-select" className="text-[11px] text-slate-300">
                    Cotation OTAN :
                  </label>
                  <select
                    id="reader-nato-select"
                    value={natoScore}
                    onChange={(e) => setNatoScore(e.target.value)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100"
                  >
                    {NATO_OPTIONS.map((o) => (
                      <option key={o.code} value={o.code}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <textarea
                rows={2}
                value={noteText}
                onChange={(e) => setNoteText(e.target.value)}
                placeholder="Commentaire de l'analyste, contexte opérationnel, recoupement terrain..."
                className="w-full rounded-lg border border-slate-800 bg-slate-950/90 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500"
              />
              <div className="flex justify-end">
                <button
                  type="button"
                  onClick={() => saveNoteMut.mutate()}
                  disabled={saveNoteMut.isPending}
                  className="rounded-lg bg-amber-600 px-3 py-1 text-xs font-semibold text-white hover:bg-amber-500 disabled:opacity-60"
                >
                  Enregistrer la qualification
                </button>
              </div>
            </div>

            {/* Corroboration multi-sources & comparaison cluster R3 */}
            {(Boolean(article.ai_cluster_id) ||
              article.corroboration_count > 0 ||
              (article.corroborated_articles && article.corroborated_articles.length > 0)) && (
              <div className="mb-4 rounded-xl border border-emerald-500/30 bg-emerald-950/20 p-3.5">
                <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                  <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-emerald-300">
                    <Link2 className="h-3.5 w-3.5" aria-hidden="true" />
                    Corroboration Multi-Sources (
                    {article.corroborated_articles?.length ?? article.corroboration_count} autre(s) dépêche(s))
                  </div>
                  {(Boolean(article.ai_cluster_id) || article.corroboration_count > 0) && (
                    <button
                      type="button"
                      onClick={() => setCompareModalOpen(true)}
                      className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#4c90f0]/50 bg-[#162436] px-2.5 py-1 text-[11px] font-semibold text-[#8abbff] hover:border-[#4c90f0] hover:bg-[#1e334d] hover:text-white transition-colors"
                    >
                      <GitCompareArrows className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Comparer les sources</span>
                    </button>
                  )}
                </div>
                {article.corroborated_articles && article.corroborated_articles.length > 0 && (
                  <ul className="space-y-1.5">
                    {article.corroborated_articles.map((cor) => (
                      <li key={cor.id} className="text-xs">
                        <button
                          type="button"
                          onClick={() => selectArticle(cor.id)}
                          className="text-left text-emerald-100 hover:text-sky-300 hover:underline"
                        >
                          <strong className="text-emerald-300">[{cor.source_name}]</strong> {cor.title}
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            {/* Alerte image recyclée (T4.1 dHash 64-bit) */}
            {article.image_recycled_flag && article.image_recycled_match && (
              <div className="mb-3 rounded-xl border border-amber-500/50 bg-amber-950/35 p-3.5 space-y-2">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="flex items-start gap-2">
                    <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" aria-hidden="true" />
                    <div>
                      <p className="text-xs font-bold text-amber-200">
                        Image potentiellement recyclée (empreinte dHash — distance {article.image_recycled_match.distance}/64 bits)
                      </p>
                      <p className="text-[11px] text-amber-100/90 mt-0.5">
                        Déjà parue il y a <strong>{article.image_recycled_match.days_apart} j</strong> le{" "}
                        {formatFullDate(article.image_recycled_match.earliest_published_at)} sur{" "}
                        <strong>{article.image_recycled_match.earliest_source}</strong>
                        {article.image_recycled_match.earliest_title ? ` — « ${article.image_recycled_match.earliest_title} »` : ""}.
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    {article.image_recycled_match.earliest_article_id && (
                      <button
                        type="button"
                        onClick={() => selectArticle(article.image_recycled_match!.earliest_article_id!)}
                        className="rounded-lg border border-amber-500/40 bg-slate-950/70 px-2.5 py-1 text-[11px] font-semibold text-amber-200 hover:bg-amber-500/20"
                      >
                        Voir d&apos;origine
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={markGenericMut.isPending}
                      onClick={() => markGenericMut.mutate(article.image_recycled_match!.fingerprint_id)}
                      className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] font-semibold text-slate-200 hover:bg-slate-800 disabled:opacity-50"
                    >
                      Ignorer (logo générique)
                    </button>
                  </div>
                </div>
              </div>
            )}

            {/* Complément Whisper CPU pour vidéo YouTube sans sous-titres (T4.2) */}
            {(article.engine === "youtube" || /youtube\.com\/watch|youtu\.be\//i.test(article.url || "")) &&
              !(article.content_clean || article.summary || "").includes("[Transcription vidéo YouTube") &&
              !(article.content_clean || article.summary || "").includes("[Transcription audio Whisper CPU") && (
                <div className="mb-3 rounded-xl border border-orange-500/35 bg-orange-950/20 p-3 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-xs text-orange-200">
                    <Mic className="h-4 w-4 text-orange-400 shrink-0" aria-hidden="true" />
                    <span>Vidéo YouTube sans sous-titres détectée : transcrire l&apos;audio localement (Whisper CPU).</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <select
                      aria-label="Langue audio YouTube"
                      value={ytLang}
                      onChange={(e) => setYtLang(e.target.value)}
                      className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-100"
                    >
                      <option value="fr">FR — Français (Très bonne)</option>
                      <option value="en">EN — Anglais (Très bonne)</option>
                      <option value="ar">AR — Arabe MSA (Correcte)</option>
                      <option value="am">AM — Amharique (Moyenne)</option>
                      <option value="so">SO — Somali (Moyenne)</option>
                    </select>
                    <button
                      type="button"
                      disabled={transcribeYtMut.isPending}
                      onClick={() => transcribeYtMut.mutate(ytLang)}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-orange-600 px-3 py-1 text-xs font-semibold text-white hover:bg-orange-500 disabled:opacity-60"
                    >
                      {transcribeYtMut.isPending ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                      ) : (
                        <Mic className="h-3.5 w-3.5" aria-hidden="true" />
                      )}
                      <span>{transcribeYtMut.isPending ? "Transcription..." : "Transcrire l'audio"}</span>
                    </button>
                  </div>
                </div>
              )}

            {/* Image héro avec gestion d'erreur propre + contrôle forensique dHash */}
            {imgSrc && (
              <div className="mb-4 space-y-1.5">
                <img
                  src={imgSrc}
                  alt=""
                  onError={(e) => {
                    e.currentTarget.style.display = "none";
                  }}
                  className="w-full max-h-72 object-cover rounded-xl border border-slate-800"
                />
                <div className="flex flex-wrap justify-end gap-2">
                  <button
                    type="button"
                    disabled={exifInspectMut.isPending}
                    onClick={() => exifInspectMut.mutate()}
                    className="inline-flex items-center gap-1 rounded-md border border-slate-800 bg-slate-900/80 px-2 py-0.5 text-[11px] font-medium text-cyan-300 hover:border-cyan-500/40 hover:text-cyan-200 disabled:opacity-50"
                  >
                    {exifInspectMut.isPending ? (
                      <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                    ) : (
                      <FileSearch className="h-3 w-3" aria-hidden="true" />
                    )}
                    <span>Analyser EXIF / GPS</span>
                  </button>
                  {!article.image_recycled_flag && (
                    <button
                      type="button"
                      disabled={checkImageMut.isPending}
                      onClick={() => checkImageMut.mutate()}
                      className="inline-flex items-center gap-1 rounded-md border border-slate-800 bg-slate-900/80 px-2 py-0.5 text-[11px] font-medium text-slate-400 hover:border-slate-700 hover:text-slate-200 disabled:opacity-50"
                    >
                      {checkImageMut.isPending ? (
                        <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                      ) : (
                        <ScanSearch className="h-3 w-3" aria-hidden="true" />
                      )}
                      <span>Vérifier l&apos;image (dHash 180 j)</span>
                    </button>
                  )}
                </div>

                {article.exif_metadata && (
                  <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-3 text-[11px] space-y-1">
                    <div className="flex items-center justify-between text-slate-300 font-semibold">
                      <span>Rapport Forensique EXIF ({article.exif_metadata.width}×{article.exif_metadata.height} {article.exif_metadata.format})</span>
                      <span className="font-mono text-[10px] text-slate-400">sha256:{article.exif_metadata.sha256.slice(0, 12)}…</span>
                    </div>
                    <div className="text-slate-400">
                      Appareil : {[article.exif_metadata.camera_make, article.exif_metadata.camera_model].filter(Boolean).join(" ") || "Non renseigné"}
                      {article.exif_metadata.software ? ` · Logiciel : ${article.exif_metadata.software}` : ""}
                      {article.exif_metadata.datetime_original ? ` · Prise de vue : ${article.exif_metadata.datetime_original}` : ""}
                    </div>
                    {article.exif_metadata.gps_lat !== null && article.exif_metadata.gps_lon !== null && (
                      <div className="flex items-center justify-between gap-2 text-emerald-300 font-semibold">
                        <span>GPS EXIF : {article.exif_metadata.gps_lat}, {article.exif_metadata.gps_lon}</span>
                        <button
                          type="button"
                          onClick={() => setActiveSection("map")}
                          className="rounded border border-emerald-500/40 bg-emerald-950/40 px-2 py-0.5 text-[10px] hover:bg-emerald-900/50"
                        >
                          Carte Tactique →
                        </button>
                      </div>
                    )}
                    {article.exif_metadata.anomalies.length > 0 && (
                      <div className="rounded-lg border border-amber-500/40 bg-amber-950/30 p-2 text-amber-200 space-y-0.5 mt-1">
                        {article.exif_metadata.anomalies.map((an, idx) => (
                          <div key={idx}>⚠ {an}</div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {/* Corps de texte avec surlignage DOM sûr des entités */}
            <div className="mt-2">
              {paragraphs.length > 0 ? (
                paragraphs.map((para, idx) => (
                  <HighlightedParagraph
                    key={idx}
                    text={para}
                    entities={article.entities || []}
                    onClickEntity={(name) => openEntityDossier(name)}
                  />
                ))
              ) : (
                <p className="text-xs italic text-slate-400">
                  Aucun corps de texte extrait. Cliquez sur le bouton d&apos;extraction plein texte ci-dessus ou ouvrez la source originale.
                </p>
              )}

              {safeHref !== "#" && (
                <div className="mt-5 pt-3 border-t border-slate-800 flex items-center justify-between gap-2">
                  <span className="text-[11px] text-slate-400 truncate">Source : {article.source_name}</span>
                  <a
                    href={safeHref}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1.5 rounded-[4px] border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-sky-300 hover:border-sky-500/60 hover:bg-slate-800 hover:text-sky-200 transition-colors shrink-0"
                  >
                    <span>Lire l&apos;article original</span>
                    <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                  </a>
                </div>
              )}
            </div>
          </>
        )}
      </div>

      {/* Modale R3 : Comparaison multi-sources du cluster */}
      <ClusterCompareModal
        open={compareModalOpen}
        onClose={() => setCompareModalOpen(false)}
        clusterKey={article?.ai_cluster_id}
        articleId={article?.id}
        titleHint={article?.title_fr || article?.title}
        onSelectArticle={selectArticle}
      />
    </aside>
  );
}
