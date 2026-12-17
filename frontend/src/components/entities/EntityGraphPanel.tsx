import { useMemo, useState } from "react";
import { Network } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import { sanitizeHexColor } from "../../utils/safe";

const W = 900;
const H = 560;

export function EntityGraphPanel({ days }: { days: number }) {
  const openEntityDossier = useDeskStore((s) => s.openEntityDossier);
  const [minWeight, setMinWeight] = useState(1);
  const [catFilter, setCatFilter] = useState("Toutes");
  const [hoveredId, setHoveredId] = useState<string | null>(null);

  const graphQuery = useQuery({
    queryKey: ["entity-graph", days, minWeight],
    queryFn: () => api.getEntityGraph(days, minWeight),
  });

  const data = graphQuery.data;
  const allNodes = data?.nodes ?? [];
  const allEdges = data?.edges ?? [];
  const nodes = useMemo(
    () => (catFilter === "Toutes" ? allNodes : allNodes.filter((n) => n.category === catFilter)),
    [allNodes, catFilter]
  );
  const visibleIds = useMemo(() => new Set(nodes.map((n) => n.id)), [nodes]);
  const edges = useMemo(
    () => allEdges.filter((e) => visibleIds.has(e.source) && visibleIds.has(e.target)),
    [allEdges, visibleIds]
  );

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
    for (const e of edges) {
      if (e.source === hoveredId) s.add(e.target);
      if (e.target === hoveredId) s.add(e.source);
    }
    return s;
  }, [hoveredId, edges]);

  return (
    <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Network className="h-4 w-4 text-sky-400" aria-hidden="true" />
          <h2 className="text-xs font-bold uppercase tracking-wider text-slate-200">
            Graphe Relationnel des Cibles ({nodes.length} acteurs • {edges.length} liaisons)
          </h2>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <select
            aria-label="Filtrer par catégorie de cible"
            value={catFilter}
            onChange={(e) => setCatFilter(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-200"
          >
            <option value="Toutes">Toutes catégories</option>
            <option value="Leader">Leaders</option>
            <option value="Faction">Factions / Groupes</option>
            <option value="Infrastructure">Infrastructures</option>
            <option value="Organisation">Organisations</option>
            <option value="Région">Régions</option>
          </select>
          <label htmlFor="graph-min-weight" className="text-slate-400">
            Co-occurrences min. :
          </label>
          <select
            id="graph-min-weight"
            value={minWeight}
            onChange={(e) => setMinWeight(Number(e.target.value))}
            className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-200"
          >
            <option value={1}>≥ 1 lien</option>
            <option value={2}>≥ 2 liens</option>
            <option value={3}>≥ 3 liens</option>
            <option value={5}>≥ 5 liens</option>
          </select>
        </div>
      </div>

      {graphQuery.isLoading ? (
        <div className="h-[460px] animate-pulse rounded-xl bg-slate-950/60" />
      ) : nodes.length === 0 ? (
        <p className="text-xs text-slate-400 text-center py-12">
          Pas assez de co-occurrences d&apos;entités sur cette période pour tracer le graphe.
        </p>
      ) : (
        <div className="rounded-xl border border-slate-800 bg-slate-950 overflow-hidden">
          <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-[520px] select-none">
            {/* Arêtes pondérées */}
            {edges.map((e) => {
              const p1 = layout.get(e.source);
              const p2 = layout.get(e.target);
              if (!p1 || !p2) return null;
              const isHighlighted = !hoveredId || e.source === hoveredId || e.target === hoveredId;
              return (
                <g key={`${e.source}--${e.target}`}>
                  <line
                    x1={p1.x}
                    y1={p1.y}
                    x2={p2.x}
                    y2={p2.y}
                    stroke={isHighlighted && hoveredId ? "#38bdf8" : "#334155"}
                    strokeWidth={Math.min(6, 1 + Math.sqrt(e.weight))}
                    opacity={isHighlighted ? 0.8 : 0.12}
                  />
                  {hoveredId && isHighlighted && (
                    <text
                      x={(p1.x + p2.x) / 2}
                      y={(p1.y + p2.y) / 2 - 4}
                      fill="#7dd3fc"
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

            {/* Nœuds Cibles */}
            {nodes.map((n) => {
              const p = layout.get(n.id);
              if (!p) return null;
              const col = sanitizeHexColor(n.color);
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
                    <circle cx={p.x} cy={p.y} r={p.r + 5} fill="none" stroke="#f43f5e" strokeWidth="2" strokeDasharray="3 3" />
                  )}
                  <circle cx={p.x} cy={p.y} r={p.r} fill={col} fillOpacity={0.35} stroke={col} strokeWidth="2" />
                  <text
                    x={p.x}
                    y={p.y + p.r + 13}
                    fill="#f1f5f9"
                    fontSize="11"
                    fontWeight="700"
                    textAnchor="middle"
                  >
                    {n.label}
                  </text>
                  <text x={p.x} y={p.y + 4} fill="#ffffff" fontSize="10" fontWeight="800" textAnchor="middle">
                    {n.mentions}
                  </text>
                </g>
              );
            })}
          </svg>
        </div>
      )}
      <p className="text-[11px] text-slate-400">
        Survolez une cible pour isoler son réseau d&apos;interactions • Cliquez sur n&apos;importe quel nœud pour ouvrir sa Fiche Cible détaillée.
      </p>
    </div>
  );
}
