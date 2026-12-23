import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Loader2,
  Network,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  X,
} from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { ApiError, api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import type {
  AiWindowHours,
  SemanticGraphResponse,
  SemanticRelationCategory,
  SemanticRelationItem,
} from "../../types/api";
import { formatRelativeTime, sanitizeHexColor } from "../../utils/safe";
import { CitedText } from "../ui/CitedText";

const W = 900;
const H = 560;

type LayerMode = "cooccurrence" | "semantic" | "hybrid";
type RelationFilter = "Toutes" | SemanticRelationCategory;

const WINDOW_OPTIONS: AiWindowHours[] = [6, 12, 24];

const RELATION_CATEGORY_META: Record<
  SemanticRelationCategory,
  { label: string; color: string; badgeClass: string; markerId: string }
> = {
  hostile: {
    label: "Hostile",
    color: "#e76a6e",
    badgeClass: "border-rose-600/50 bg-rose-950/60 text-rose-200",
    markerId: "ov-sem-arrow-hostile",
  },
  cooperation: {
    label: "Coopération",
    color: "#43bf7b",
    badgeClass: "border-emerald-700/50 bg-emerald-950/60 text-emerald-200",
    markerId: "ov-sem-arrow-cooperation",
  },
  diplomatie: {
    label: "Diplomatie",
    color: "#4c90f0",
    badgeClass: "border-[#4c90f0]/50 bg-[#162436] text-[#8abbff]",
    markerId: "ov-sem-arrow-diplomatie",
  },
  economie: {
    label: "Économie",
    color: "#ec9a3c",
    badgeClass: "border-amber-600/50 bg-amber-950/60 text-amber-200",
    markerId: "ov-sem-arrow-economie",
  },
  operation: {
    label: "Opération",
    color: "#a855f7",
    badgeClass: "border-purple-500/50 bg-purple-950/60 text-purple-200",
    markerId: "ov-sem-arrow-operation",
  },
  autre: {
    label: "Autre",
    color: "#8f99a8",
    badgeClass: "border-[#2f343c] bg-[#252a31] text-slate-300",
    markerId: "ov-sem-arrow-autre",
  },
};

interface MergedGraphNode {
  id: string;
  label: string;
  category: string;
  color: string;
  mentions: number;
  mentions_24h: number;
  velocity: number;
  is_surging: boolean;
  is_ai_node?: boolean;
}

interface SemanticErrorState {
  status: number;
  message: string;
}

function getRelMeta(cat: string) {
  if (cat in RELATION_CATEGORY_META) {
    return RELATION_CATEGORY_META[cat as SemanticRelationCategory];
  }
  return RELATION_CATEGORY_META.autre;
}

export function EntityGraphPanel({ days }: { days: number }) {
  const openEntityDossier = useDeskStore((s) => s.openEntityDossier);
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const selectArticle = useDeskStore((s) => s.selectArticle);
  const pushToast = useDeskStore((s) => s.pushToast);

  // Contrôles co-occurrences existants
  const [minWeight, setMinWeight] = useState(1);
  const [catFilter, setCatFilter] = useState("Toutes");
  const [hoveredId, setHoveredId] = useState<string | null>(null);

  // Contrôles R5 relations sémantiques IA
  const [hours, setHours] = useState<AiWindowHours>(24);
  const [layerMode, setLayerMode] = useState<LayerMode>("cooccurrence");
  const [relTypeFilter, setRelTypeFilter] = useState<RelationFilter>("Toutes");
  const [semanticData, setSemanticData] = useState<SemanticGraphResponse | null>(null);
  const [semanticLoading, setSemanticLoading] = useState(false);
  const [semanticError, setSemanticError] = useState<SemanticErrorState | null>(null);
  const [hoveredRelIdx, setHoveredRelIdx] = useState<number | null>(null);
  const [selectedRelIdx, setSelectedRelIdx] = useState<number | null>(null);

  const semanticReqSeqRef = useRef(0);

  const graphQuery = useQuery({
    queryKey: ["entity-graph", days, minWeight],
    queryFn: () => api.getEntityGraph(days, minWeight),
  });

  const openArticle = useCallback(
    (articleId: number) => {
      setActiveSection("desk");
      selectArticle(articleId);
    },
    [selectArticle, setActiveSection]
  );

  // Lecture passive du cache R5 lors du montage / changement d'intervalle (jamais d'appel LLM automatique)
  useEffect(() => {
    const reqId = ++semanticReqSeqRef.current;
    let active = true;
    setSemanticError(null);
    setHoveredRelIdx(null);
    setSelectedRelIdx(null);

    api
      .getAiModuleCache<SemanticGraphResponse>("r5_semantic", `r5_semantic:${hours}h`)
      .then((res) => {
        if (!active || semanticReqSeqRef.current !== reqId) return;
        if (res.cached && res.data) {
          setSemanticData({
            ...res.data,
            cached: true,
            cached_at: res.cached_at ?? res.data.cached_at ?? "",
            cache_key: res.cache_key || res.data.cache_key,
          });
        } else {
          setSemanticData(null);
        }
      })
      .catch(() => {
        if (!active || semanticReqSeqRef.current !== reqId) return;
        setSemanticData(null);
      });

    return () => {
      active = false;
    };
  }, [hours]);

  const extractSemanticRelations = useCallback(
    async (forceRefresh = false) => {
      const reqId = ++semanticReqSeqRef.current;
      setSemanticLoading(true);
      setSemanticError(null);
      setHoveredRelIdx(null);
      setSelectedRelIdx(null);

      try {
        const res = await api.extractSemanticEntityGraph(hours, forceRefresh);
        if (semanticReqSeqRef.current !== reqId) return;
        setSemanticData(res);
        setLayerMode((prev) => (prev === "cooccurrence" ? "hybrid" : prev));
        pushToast(
          forceRefresh
            ? `Relations sémantiques ${hours}h actualisées (${res.relations.length} liens).`
            : res.cached
              ? `Relations sémantiques ${hours}h restaurées depuis le cache.`
              : `${res.relations.length} relation(s) sémantique(s) extraite(s) sur ${hours}h.`,
          "success"
        );
      } catch (err) {
        if (semanticReqSeqRef.current !== reqId) return;
        const status = err instanceof ApiError ? err.status : 502;
        const message =
          err instanceof Error
            ? err.message
            : "Erreur inattendue lors de l'extraction des relations IA.";
        setSemanticError({ status, message });
        if (status === 503) {
          pushToast(
            "Moteur IA désactivé ou indisponible (503). Activez un fournisseur dans l'onglet IA.",
            "warning"
          );
        } else if (status === 400) {
          pushToast(message, "warning");
        } else {
          pushToast(message, "error");
        }
      } finally {
        if (semanticReqSeqRef.current === reqId) {
          setSemanticLoading(false);
        }
      }
    },
    [hours, pushToast]
  );

  const data = graphQuery.data;
  const cooccurrenceNodes = data?.nodes ?? [];
  const allCoEdges = data?.edges ?? [];

  // Relations sémantiques actives selon le calque et le filtre de catégorie relationnelle
  const activeSemanticRelations = useMemo(() => {
    if (layerMode === "cooccurrence" || !semanticData) return [];
    const rels = semanticData.relations ?? [];
    if (relTypeFilter === "Toutes") return rels;
    return rels.filter((r) => r.relation_category === relTypeFilter);
  }, [layerMode, relTypeFilter, semanticData]);

  // Fusion des nœuds co-occurrence + extra_nodes IA (dédupliqués par id) AVANT layout et visibleIds
  const mergedNodes = useMemo<MergedGraphNode[]>(() => {
    const byId = new Map<string, MergedGraphNode>();
    for (const n of cooccurrenceNodes) {
      byId.set(n.id, { ...n, is_ai_node: false });
    }
    if (semanticData) {
      for (const ex of semanticData.extra_nodes ?? []) {
        if (!byId.has(ex.id)) {
          byId.set(ex.id, {
            id: ex.id,
            label: ex.label || ex.id,
            category: ex.category || "Autre",
            color: ex.color || "#8f99a8",
            mentions: Math.max(1, ex.mentions || 1),
            mentions_24h: 0,
            velocity: 0,
            is_surging: false,
            is_ai_node: true,
          });
        }
      }
      // Garde-fou : si une relation active référence un acteur absent des deux listes
      for (const rel of activeSemanticRelations) {
        if (rel.source_actor && !byId.has(rel.source_actor)) {
          byId.set(rel.source_actor, {
            id: rel.source_actor,
            label: rel.source_actor,
            category: "Autre",
            color: "#8f99a8",
            mentions: 1,
            mentions_24h: 0,
            velocity: 0,
            is_surging: false,
            is_ai_node: true,
          });
        }
        if (rel.target_actor && !byId.has(rel.target_actor)) {
          byId.set(rel.target_actor, {
            id: rel.target_actor,
            label: rel.target_actor,
            category: "Autre",
            color: "#8f99a8",
            mentions: 1,
            mentions_24h: 0,
            velocity: 0,
            is_surging: false,
            is_ai_node: true,
          });
        }
      }
    }
    return Array.from(byId.values());
  }, [cooccurrenceNodes, semanticData, activeSemanticRelations]);

  // En mode semantic / hybrid, préserver les extrémités des arêtes sémantiques actives
  const visibleIds = useMemo(() => {
    const ids = new Set<string>();
    for (const n of mergedNodes) {
      if (catFilter === "Toutes" || n.category === catFilter) {
        if (layerMode === "semantic") {
          // En calque "Relations IA" seul, on inclut uniquement les nœuds portés par les relations sémantiques (ou extra_nodes s'ils sont liés)
          continue;
        }
        ids.add(n.id);
      }
    }
    if (layerMode !== "cooccurrence") {
      for (const rel of activeSemanticRelations) {
        if (rel.source_actor) ids.add(rel.source_actor);
        if (rel.target_actor) ids.add(rel.target_actor);
      }
    }
    return ids;
  }, [mergedNodes, catFilter, layerMode, activeSemanticRelations]);

  const nodes = useMemo(
    () => mergedNodes.filter((n) => visibleIds.has(n.id)),
    [mergedNodes, visibleIds]
  );

  const cooccurrenceEdges = useMemo(() => {
    if (layerMode === "semantic") return [];
    return allCoEdges.filter((e) => visibleIds.has(e.source) && visibleIds.has(e.target));
  }, [allCoEdges, layerMode, visibleIds]);

  // Disposition radiale déterministe en anneaux (cibles centrales à fort volume au centre, satellites autour)
  const layout = useMemo(() => {
    const pos = new Map<string, { x: number; y: number; r: number }>();
    const cx = W / 2;
    const cy = H / 2;
    const sorted = [...nodes].sort((a, b) => b.mentions - a.mentions);
    const maxM = Math.max(1, sorted[0]?.mentions || 1);

    sorted.forEach((n, idx) => {
      const r = 10 + (n.mentions / maxM) * 18;
      if (idx === 0) {
        pos.set(n.id, { x: cx, y: cy, r });
      } else if (idx <= 8) {
        const angle = ((idx - 1) / Math.min(8, sorted.length - 1)) * Math.PI * 2 - Math.PI / 2;
        pos.set(n.id, { x: cx + Math.cos(angle) * 145, y: cy + Math.sin(angle) * 115, r });
      } else {
        const ringCount = Math.max(1, sorted.length - 9);
        const angle = ((idx - 9) / ringCount) * Math.PI * 2;
        pos.set(n.id, { x: cx + Math.cos(angle) * 320, y: cy + Math.sin(angle) * 220, r });
      }
    });
    return pos;
  }, [nodes]);

  const neighborSet = useMemo(() => {
    if (!hoveredId) return null;
    const s = new Set<string>([hoveredId]);
    for (const e of cooccurrenceEdges) {
      if (e.source === hoveredId) s.add(e.target);
      if (e.target === hoveredId) s.add(e.source);
    }
    for (const rel of activeSemanticRelations) {
      if (rel.source_actor === hoveredId) s.add(rel.target_actor);
      if (rel.target_actor === hoveredId) s.add(rel.source_actor);
    }
    return s;
  }, [hoveredId, cooccurrenceEdges, activeSemanticRelations]);

  // Pré-calcul géométrique des arcs courbés pour séparer proprement les arcs parallèles/bidirectionnels
  const semanticGeometry = useMemo(() => {
    const pairCounts = new Map<string, number>();
    for (const rel of activeSemanticRelations) {
      const pairKey = [rel.source_actor, rel.target_actor].sort().join("::");
      pairCounts.set(pairKey, (pairCounts.get(pairKey) ?? 0) + 1);
    }
    const pairSeen = new Map<string, number>();

    return activeSemanticRelations.map((rel, idx) => {
      const p1 = layout.get(rel.source_actor);
      const p2 = layout.get(rel.target_actor);
      if (!p1 || !p2) return null;

      const pairKey = [rel.source_actor, rel.target_actor].sort().join("::");
      const totalForPair = pairCounts.get(pairKey) ?? 1;
      const slot = pairSeen.get(pairKey) ?? 0;
      pairSeen.set(pairKey, slot + 1);

      const dx = p2.x - p1.x;
      const dy = p2.y - p1.y;
      const dist = Math.hypot(dx, dy) || 1;
      const ux = dx / dist;
      const uy = dy / dist;

      // Normale canonique indépendante du sens pour garantir que A->B et B->A courbent en sens opposés
      const canonicalSign = rel.source_actor <= rel.target_actor ? 1 : -1;
      const nx = -uy * canonicalSign;
      const ny = ux * canonicalSign;

      let curveOffset = 26;
      if (totalForPair > 1) {
        const centered = slot - (totalForPair - 1) / 2;
        curveOffset = (centered === 0 ? 0.5 : centered) * 44;
      }

      const sx = p1.x + ux * (p1.r + 3);
      const sy = p1.y + uy * (p1.r + 3);
      const ex = p2.x - ux * (p2.r + 8);
      const ey = p2.y - uy * (p2.r + 8);

      const mx = (sx + ex) / 2 + nx * curveOffset;
      const my = (sy + ey) / 2 + ny * curveOffset;

      // Point milieu de la courbe quadratique à t=0.5
      const lx = 0.25 * sx + 0.5 * mx + 0.25 * ex;
      const ly = 0.25 * sy + 0.5 * my + 0.25 * ey;

      return {
        idx,
        rel,
        pathD: `M ${sx.toFixed(1)} ${sy.toFixed(1)} Q ${mx.toFixed(1)} ${my.toFixed(1)} ${ex.toFixed(1)} ${ey.toFixed(1)}`,
        lx,
        ly,
        meta: getRelMeta(rel.relation_category),
      };
    });
  }, [activeSemanticRelations, layout]);

  const inspectedIndex = selectedRelIdx ?? hoveredRelIdx;
  const inspectedRelation: SemanticRelationItem | null =
    inspectedIndex != null && activeSemanticRelations[inspectedIndex]
      ? activeSemanticRelations[inspectedIndex]
      : null;

  const totalEdgesDisplayed = cooccurrenceEdges.length + activeSemanticRelations.length;

  return (
    <div className="ov-card rounded-md p-4 space-y-3">
      {/* En-tête & contrôles R5 + Co-occurrences */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Network className="h-4 w-4 text-[#4c90f0]" aria-hidden="true" />
          <h2 className="text-xs font-bold uppercase tracking-wider text-slate-200 ov-tabular">
            Graphe Relationnel des Cibles ({nodes.length} acteurs • {totalEdgesDisplayed} liaisons)
          </h2>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          {/* Contrôles co-occurrences existants */}
          <select
            aria-label="Filtrer par catégorie de cible"
            value={catFilter}
            onChange={(e) => setCatFilter(e.target.value)}
            className="rounded border border-[#2f343c] bg-[#111418] px-2 py-1 text-xs text-slate-200"
          >
            <option value="Toutes">Toutes catégories</option>
            <option value="Leader">Leaders</option>
            <option value="Faction">Factions / Groupes</option>
            <option value="Infrastructure">Infrastructures</option>
            <option value="Organisation">Organisations</option>
            <option value="Région">Régions</option>
            <option value="Autre">Autre (IA)</option>
          </select>

          <label htmlFor="graph-min-weight" className="text-slate-400">
            Co-occurrences min. :
          </label>
          <select
            id="graph-min-weight"
            value={minWeight}
            onChange={(e) => setMinWeight(Number(e.target.value))}
            className="rounded border border-[#2f343c] bg-[#111418] px-2 py-1 text-xs text-slate-200"
          >
            <option value={1}>≥ 1 lien</option>
            <option value={2}>≥ 2 liens</option>
            <option value={3}>≥ 3 liens</option>
            <option value={5}>≥ 5 liens</option>
          </select>
        </div>
      </div>

      {/* Barre d'outils R5 : Intervalle 6h/12h/24h, Extraction IA, Calque, Filtre relationnel */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-[#2f343c] bg-[#111418] px-3 py-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[11px] font-semibold text-slate-400">Fenêtre IA :</span>
          <div
            role="group"
            aria-label="Fenêtre d'extraction sémantique IA"
            className="inline-flex rounded border border-[#2f343c] bg-[#1c2127] p-0.5"
          >
            {WINDOW_OPTIONS.map((opt) => {
              const active = hours === opt;
              return (
                <button
                  key={opt}
                  type="button"
                  aria-pressed={active}
                  disabled={semanticLoading}
                  onClick={() => setHours(opt)}
                  className={`rounded-[3px] px-2 py-0.5 text-[11px] font-semibold ov-tabular transition-colors disabled:opacity-60 ${
                    active
                      ? "bg-[#2d72d2] text-white"
                      : "text-slate-300 hover:bg-[#252a31] hover:text-white"
                  }`}
                >
                  {opt}h
                </button>
              );
            })}
          </div>

          <button
            type="button"
            disabled={semanticLoading}
            onClick={() => void extractSemanticRelations(false)}
            className="inline-flex items-center gap-1.5 rounded border border-[#4c90f0]/60 bg-[#2d72d2] px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-[#215db0] disabled:opacity-50 transition-colors"
          >
            {semanticLoading ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            Extraire relations IA
          </button>

          {semanticData && (
            <button
              type="button"
              disabled={semanticLoading}
              onClick={() => void extractSemanticRelations(true)}
              title="Réactualiser les relations IA sur cette fenêtre"
              className="inline-flex items-center gap-1 rounded border border-[#2f343c] bg-[#252a31] px-2 py-1 text-[11px] font-semibold text-slate-200 hover:border-[#4c90f0] hover:text-white disabled:opacity-50 transition-colors"
            >
              <RefreshCw
                className={`h-3 w-3 ${semanticLoading ? "animate-spin" : ""}`}
                aria-hidden="true"
              />
              Actualiser
            </button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Sélecteur de calque */}
          <div
            role="group"
            aria-label="Calque du graphe"
            className="inline-flex rounded border border-[#2f343c] bg-[#1c2127] p-0.5"
          >
            {(
              [
                { id: "cooccurrence", label: "Co-occurrences" },
                { id: "semantic", label: "Relations IA" },
                { id: "hybrid", label: "Hybride" },
              ] as const
            ).map((layer) => {
              const active = layerMode === layer.id;
              return (
                <button
                  key={layer.id}
                  type="button"
                  aria-pressed={active}
                  onClick={() => {
                    setLayerMode(layer.id);
                    setHoveredRelIdx(null);
                    setSelectedRelIdx(null);
                  }}
                  className={`rounded-[3px] px-2 py-0.5 text-[11px] font-semibold transition-colors ${
                    active
                      ? "bg-[#2d72d2] text-white"
                      : "text-slate-300 hover:bg-[#252a31] hover:text-white"
                  }`}
                >
                  {layer.label}
                </button>
              );
            })}
          </div>

          {/* Filtre par catégorie de relation sémantique */}
          <select
            aria-label="Filtrer par type de relation IA"
            value={relTypeFilter}
            onChange={(e) => {
              setRelTypeFilter(e.target.value as RelationFilter);
              setHoveredRelIdx(null);
              setSelectedRelIdx(null);
            }}
            className="rounded border border-[#2f343c] bg-[#1c2127] px-2 py-1 text-[11px] text-slate-200"
          >
            <option value="Toutes">Toutes relations</option>
            <option value="hostile">Hostile</option>
            <option value="cooperation">Coopération</option>
            <option value="diplomatie">Diplomatie</option>
            <option value="economie">Économie</option>
            <option value="operation">Opération</option>
            <option value="autre">Autre</option>
          </select>
        </div>
      </div>

      {/* Résumé sémantique & statut cache lorsque des relations sont disponibles */}
      {semanticData && layerMode !== "cooccurrence" && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-[#4c90f0]/30 bg-[#162436]/50 px-3 py-2 text-xs">
          <p className="text-slate-200 min-w-0 flex-1">
            <span className="font-bold text-[#8abbff] mr-1.5">
              Relations IA ({semanticData.hours ?? hours}h) :
            </span>
            {semanticData.summary || `${activeSemanticRelations.length} relation(s) orientée(s) affichée(s).`}
          </p>
          <div className="flex items-center gap-2 text-[10px] text-slate-400 shrink-0 ov-tabular">
            <span
              className={`rounded border px-1.5 py-0.5 ov-mono ${
                semanticData.cached
                  ? "border-emerald-700/50 bg-emerald-950/50 text-emerald-300"
                  : "border-[#4c90f0]/40 bg-[#162436] text-[#8abbff]"
              }`}
            >
              {semanticData.cached ? "Cache" : "Analyse IA"}
            </span>
            {semanticData.cached_at && <span>{formatRelativeTime(semanticData.cached_at)}</span>}
          </div>
        </div>
      )}

      {/* Bannière erreur R5 (503 / 400 / 502) */}
      {semanticError && (
        <div
          role="alert"
          className={`rounded border p-3 ${
            semanticError.status === 503
              ? "border-amber-600/50 bg-amber-950/40 text-amber-100"
              : semanticError.status === 400
                ? "border-amber-600/40 bg-amber-950/30 text-amber-200"
                : "border-rose-600/50 bg-rose-950/40 text-rose-100"
          }`}
        >
          <div className="flex items-start justify-between gap-2">
            <div className="flex items-start gap-2 min-w-0">
              {semanticError.status === 503 ? (
                <ShieldAlert className="h-4 w-4 shrink-0 text-amber-400 mt-0.5" aria-hidden="true" />
              ) : (
                <AlertTriangle className="h-4 w-4 shrink-0 text-rose-400 mt-0.5" aria-hidden="true" />
              )}
              <div className="space-y-0.5 min-w-0">
                <div className="text-xs font-bold uppercase tracking-wider">
                  {semanticError.status === 503
                    ? "IA désactivée ou indisponible (503)"
                    : semanticError.status === 400
                      ? `Fenêtre ${hours}h vide ou insuffisante (400)`
                      : `Erreur d'extraction des relations IA (${semanticError.status})`}
                </div>
                <p className="text-xs opacity-90">{semanticError.message}</p>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setSemanticError(null)}
              aria-label="Fermer l'alerte"
              className="rounded p-1 text-slate-300 hover:bg-[#252a31] hover:text-white"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        </div>
      )}

      {/* Canvas Graphe SVG */}
      {graphQuery.isLoading && layerMode === "cooccurrence" ? (
        <div className="h-[460px] animate-pulse rounded bg-[#111418]" />
      ) : layerMode === "semantic" && !semanticData ? (
        <div className="rounded border border-[#2f343c] bg-[#111418] py-12 px-4 text-center space-y-2.5">
          <p className="text-xs text-slate-300">
            Aucune relation sémantique en cache pour la fenêtre {hours}h.
          </p>
          <button
            type="button"
            disabled={semanticLoading}
            onClick={() => void extractSemanticRelations(false)}
            className="inline-flex items-center gap-1.5 rounded border border-[#4c90f0]/60 bg-[#2d72d2] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#215db0] disabled:opacity-50"
          >
            <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            Extraire relations IA ({hours}h)
          </button>
        </div>
      ) : nodes.length === 0 ? (
        <p className="text-xs text-slate-400 text-center py-12">
          Pas assez de co-occurrences ou de relations sur cette période pour tracer le graphe.
        </p>
      ) : (
        <div className="rounded border border-[#2f343c] bg-[#111418] overflow-hidden">
          <svg
            role="img"
            aria-label="Graphe relationnel des cibles et relations sémantiques"
            viewBox={`0 0 ${W} ${H}`}
            className="w-full h-[520px] select-none"
          >
            <defs>
              {(Object.entries(RELATION_CATEGORY_META) as Array<
                [SemanticRelationCategory, (typeof RELATION_CATEGORY_META)[SemanticRelationCategory]]
              >).map(([cat, meta]) => (
                <marker
                  key={cat}
                  id={meta.markerId}
                  viewBox="0 0 10 10"
                  refX="8"
                  refY="5"
                  markerWidth="6"
                  markerHeight="6"
                  orient="auto-start-reverse"
                >
                  <path d="M 0 1 L 10 5 L 0 9 z" fill={meta.color} />
                </marker>
              ))}
            </defs>

            {/* Arêtes de co-occurrence pondérées */}
            {cooccurrenceEdges.map((e) => {
              const p1 = layout.get(e.source);
              const p2 = layout.get(e.target);
              if (!p1 || !p2) return null;
              const isHighlighted =
                !hoveredId || e.source === hoveredId || e.target === hoveredId;
              return (
                <g key={`${e.source}--${e.target}`}>
                  <line
                    x1={p1.x}
                    y1={p1.y}
                    x2={p2.x}
                    y2={p2.y}
                    stroke={isHighlighted && hoveredId ? "#4c90f0" : "#2f343c"}
                    strokeWidth={Math.min(6, 1 + Math.sqrt(e.weight))}
                    opacity={layerMode === "hybrid" ? (isHighlighted ? 0.45 : 0.08) : isHighlighted ? 0.8 : 0.12}
                  />
                  {hoveredId && isHighlighted && (
                    <text
                      x={(p1.x + p2.x) / 2}
                      y={(p1.y + p2.y) / 2 - 4}
                      fill="#8abbff"
                      fontSize="10"
                      fontWeight="700"
                      textAnchor="middle"
                    >
                      ×{e.weight}
                    </text>
                  )}
                </g>
              );
            })}

            {/* Arêtes sémantiques orientées & courbées (R5) */}
            {semanticGeometry.map((geom) => {
              if (!geom) return null;
              const { idx, rel, pathD, lx, ly, meta } = geom;
              const isSelected = selectedRelIdx === idx;
              const isHovered = hoveredRelIdx === idx;
              const nodeMatch =
                !hoveredId ||
                rel.source_actor === hoveredId ||
                rel.target_actor === hoveredId;
              const activeOpacity =
                isSelected || isHovered ? 1 : nodeMatch ? 0.88 : 0.16;
              const labelText = `[${rel.relation_label}]`;
              const pillWidth = Math.max(46, Math.min(180, labelText.length * 6.2 + 12));

              return (
                <g
                  key={`sem-${idx}-${rel.source_actor}-${rel.target_actor}-${rel.relation_label}`}
                  className="cursor-pointer"
                  opacity={activeOpacity}
                  onMouseEnter={() => setHoveredRelIdx(idx)}
                  onMouseLeave={() => setHoveredRelIdx((prev) => (prev === idx ? null : prev))}
                  onClick={(e) => {
                    e.stopPropagation();
                    setSelectedRelIdx((prev) => (prev === idx ? null : idx));
                  }}
                >
                  {/* Zone de frappe invisible élargie pour faciliter le clic/survol */}
                  <path d={pathD} fill="none" stroke="transparent" strokeWidth={12} />
                  <path
                    d={pathD}
                    fill="none"
                    stroke={meta.color}
                    strokeWidth={isSelected || isHovered ? 2.75 : 1.75}
                    markerEnd={`url(#${meta.markerId})`}
                  />
                  <rect
                    x={lx - pillWidth / 2}
                    y={ly - 9}
                    width={pillWidth}
                    height={16}
                    rx={3}
                    fill="#111418"
                    fillOpacity={0.92}
                    stroke={meta.color}
                    strokeWidth={isSelected || isHovered ? 1.25 : 0.75}
                  />
                  <text
                    x={lx}
                    y={ly + 2}
                    fill="#f6f7f9"
                    fontSize="9.5"
                    fontWeight="600"
                    textAnchor="middle"
                  >
                    {labelText.length > 26 ? `${labelText.slice(0, 24)}…` : labelText}
                  </text>
                </g>
              );
            })}

            {/* Nœuds Cibles (co-occurrence + extra_nodes IA) */}
            {nodes.map((n) => {
              const p = layout.get(n.id);
              if (!p) return null;
              const col = sanitizeHexColor(n.color, "#4c90f0");
              const dimmed = neighborSet !== null && !neighborSet.has(n.id);
              return (
                <g
                  key={n.id}
                  className="cursor-pointer"
                  opacity={dimmed ? 0.2 : 1}
                  onMouseEnter={() => setHoveredId(n.id)}
                  onMouseLeave={() => setHoveredId(null)}
                  onClick={() => openEntityDossier(n.id)}
                >
                  {n.is_surging && (
                    <circle
                      cx={p.x}
                      cy={p.y}
                      r={p.r + 5}
                      fill="none"
                      stroke="#e76a6e"
                      strokeWidth="2"
                      strokeDasharray="3 3"
                    />
                  )}
                  {n.is_ai_node && (
                    <circle
                      cx={p.x}
                      cy={p.y}
                      r={p.r + 4}
                      fill="none"
                      stroke="#4c90f0"
                      strokeWidth="1.2"
                      strokeDasharray="2 2"
                    />
                  )}
                  <circle
                    cx={p.x}
                    cy={p.y}
                    r={p.r}
                    fill={col}
                    fillOpacity={0.35}
                    stroke={col}
                    strokeWidth="2"
                  />
                  <text
                    x={p.x}
                    y={p.y + p.r + 13}
                    fill="#f6f7f9"
                    fontSize="11"
                    fontWeight="700"
                    textAnchor="middle"
                  >
                    {n.label}
                  </text>
                  <text
                    x={p.x}
                    y={p.y + 4}
                    fill="#ffffff"
                    fontSize="10"
                    fontWeight="800"
                    textAnchor="middle"
                  >
                    {n.mentions}
                  </text>
                </g>
              );
            })}
          </svg>
        </div>
      )}

      {/* Légende couleurs R5 quand relations IA actives */}
      {layerMode !== "cooccurrence" && (
        <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-300">
          <span className="text-slate-400 font-semibold">Catégories orientées :</span>
          {(Object.entries(RELATION_CATEGORY_META) as Array<
            [SemanticRelationCategory, (typeof RELATION_CATEGORY_META)[SemanticRelationCategory]]
          >).map(([cat, meta]) => (
            <span
              key={cat}
              className={`inline-flex items-center gap-1.5 rounded-[3px] border px-2 py-0.5 text-[10px] font-semibold ${meta.badgeClass}`}
            >
              <span
                className="h-1.5 w-1.5 rounded-full"
                style={{ backgroundColor: meta.color }}
                aria-hidden="true"
              />
              {meta.label}
            </span>
          ))}
        </div>
      )}

      {/* Panneau inspecteur de relation sémantique (survol ou clic) */}
      {inspectedRelation && (
        <section
          aria-label="Détail de la relation sémantique sélectionnée"
          className="rounded border border-[#4c90f0]/50 bg-[#111418] p-3.5 space-y-2"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5 text-xs font-bold text-slate-100">
              <span className="rounded border border-[#2f343c] bg-[#1c2127] px-2 py-0.5">
                {inspectedRelation.source_actor}
              </span>
              <ArrowRight className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
              <span
                className={`rounded border px-2 py-0.5 text-[11px] font-semibold ${
                  getRelMeta(inspectedRelation.relation_category).badgeClass
                }`}
              >
                [{inspectedRelation.relation_label}]
              </span>
              <ArrowRight className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
              <span className="rounded border border-[#2f343c] bg-[#1c2127] px-2 py-0.5">
                {inspectedRelation.target_actor}
              </span>
            </div>

            {selectedRelIdx !== null && (
              <button
                type="button"
                onClick={() => setSelectedRelIdx(null)}
                aria-label="Fermer l'inspecteur de relation"
                className="rounded border border-[#2f343c] bg-[#1c2127] p-1 text-slate-300 hover:border-[#4c90f0] hover:text-white"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            )}
          </div>

          <p className="text-xs leading-5 text-slate-200">
            <CitedText text={inspectedRelation.evidence} onSelectArticle={openArticle} />
          </p>

          {inspectedRelation.article_ids && inspectedRelation.article_ids.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 pt-1">
              <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                Sources :
              </span>
              {inspectedRelation.article_ids.map((artId) => (
                <button
                  key={artId}
                  type="button"
                  onClick={() => openArticle(artId)}
                  className="rounded-[3px] border border-[#4c90f0]/45 bg-[#4c90f0]/15 px-1.5 py-0.5 ov-mono text-[10px] font-semibold text-[#8abbff] hover:border-[#4c90f0] hover:bg-[#4c90f0]/30 hover:text-white transition-colors"
                >
                  #{artId}
                </button>
              ))}
            </div>
          )}
        </section>
      )}

      <p className="text-[11px] text-slate-400">
        Survolez une cible pour isoler son réseau d&apos;interactions • Cliquez sur un nœud pour ouvrir sa Fiche Cible • Cliquez sur un arc orienté IA pour verrouiller la preuve et ouvrir les dépêches sourcées.
      </p>
    </div>
  );
}
