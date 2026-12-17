import { useEffect, useMemo, useRef, useState } from "react";
import L from "leaflet";
import { Download, Flame, Globe2, Layers, MapPin, RefreshCw, ShieldAlert } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import type { GeoHotspot } from "../../types/api";
import { formatRelativeTime, sanitizeHexColor } from "../../utils/safe";

const MAP_WINDOWS = [
  { hours: 24, label: "24h" },
  { hours: 48, label: "48h" },
  { hours: 168, label: "7j" },
  { hours: 720, label: "30j" },
];

// Projection équirectangulaire locale centrée Corne de l'Afrique / Mer Rouge (pour mode SVG offline & export)
const SVG_BOUNDS = { minLon: 24, maxLon: 55, minLat: -5, maxLat: 31 };
const SVG_W = 860;
const SVG_H = 560;

function projectToSvg(lat: number, lon: number): [number, number] {
  const x = ((lon - SVG_BOUNDS.minLon) / (SVG_BOUNDS.maxLon - SVG_BOUNDS.minLon)) * SVG_W;
  const y = ((SVG_BOUNDS.maxLat - lat) / (SVG_BOUNDS.maxLat - SVG_BOUNDS.minLat)) * SVG_H;
  return [Math.max(18, Math.min(SVG_W - 18, x)), Math.max(18, Math.min(SVG_H - 18, y))];
}

type BasemapMode = "dark" | "satellite" | "osm" | "svg";

const BASEMAP_OPTIONS: Array<{ id: BasemapMode; label: string }> = [
  { id: "dark", label: "Tactique Sombre" },
  { id: "satellite", label: "Satellite" },
  { id: "osm", label: "OpenStreetMap" },
  { id: "svg", label: "SVG Offline" },
];

export function GeoMapView() {
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const selectArticle = useDeskStore((s) => s.selectArticle);
  const pushToast = useDeskStore((s) => s.pushToast);

  const [hours, setHours] = useState(48);
  const [country, setCountry] = useState("");
  const [urgentOnly, setUrgentOnly] = useState(false);
  const [basemap, setBasemap] = useState<BasemapMode>("dark");
  const [selectedName, setSelectedName] = useState<string | null>(null);

  const renderMode = basemap === "svg" ? "svg" : "leaflet";

  const mapDivRef = useRef<HTMLDivElement | null>(null);
  const mapInstanceRef = useRef<L.Map | null>(null);
  const tileGroupRef = useRef<L.LayerGroup | null>(null);
  const layerGroupRef = useRef<L.LayerGroup | null>(null);
  const svgRef = useRef<SVGSVGElement | null>(null);

  const qc = useQueryClient();

  const mapQuery = useQuery({
    queryKey: ["geo-map", hours, country, urgentOnly],
    queryFn: ({ signal }) => api.getGeoMap(hours, country || undefined, urgentOnly, signal),
  });

  const backfillMut = useMutation({
    mutationFn: () => api.backfillGeo(),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["geo-map"] });
      pushToast(res.message, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const data = mapQuery.data;
  const hotspots = data?.hotspots ?? [];
  const corridors = data?.corridors ?? [];

  const selectedHotspot: GeoHotspot | null = useMemo(() => {
    if (!hotspots.length) return null;
    if (selectedName) {
      return hotspots.find((h) => h.name === selectedName) || hotspots[0];
    }
    return hotspots[0];
  }, [hotspots, selectedName]);

  // Initialisation & nettoyage Leaflet (100 % sans clé API)
  useEffect(() => {
    if (renderMode !== "leaflet" || !mapDivRef.current) return;
    if (!mapInstanceRef.current) {
      const map = L.map(mapDivRef.current, {
        center: [11.8, 42.6],
        zoom: 5,
        zoomControl: true,
        attributionControl: true,
      });
      tileGroupRef.current = L.layerGroup().addTo(map);
      layerGroupRef.current = L.layerGroup().addTo(map);
      mapInstanceRef.current = map;
    }

    return () => {
      if (mapInstanceRef.current) {
        mapInstanceRef.current.remove();
        mapInstanceRef.current = null;
        tileGroupRef.current = null;
        layerGroupRef.current = null;
      }
    };
  }, [renderMode]);

  // Changement de fond de carte gratuit sans clé API (conserve le zoom et la position)
  useEffect(() => {
    const tiles = tileGroupRef.current;
    if (renderMode !== "leaflet" || !tiles) return;
    tiles.clearLayers();

    if (basemap === "dark") {
      // Esri World Dark Gray Canvas (fond sombre tactique natif + étiquettes, 0 clé API)
      L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        {
          attribution: "Tiles &copy; Esri &mdash; Esri, HERE, Garmin, OpenStreetMap",
          maxZoom: 16,
        }
      ).addTo(tiles);
      L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}",
        {
          maxZoom: 16,
          opacity: 0.9,
        }
      ).addTo(tiles);
    } else if (basemap === "satellite") {
      // Esri World Imagery Satellite + frontières et villes (0 clé API)
      L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        {
          attribution: "Tiles &copy; Esri &mdash; Source: Esri, Maxar, Earthstar Geographics",
          maxZoom: 17,
        }
      ).addTo(tiles);
      L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}",
        {
          maxZoom: 17,
          opacity: 0.85,
        }
      ).addTo(tiles);
    } else if (basemap === "osm") {
      // OpenStreetMap standard libre (0 clé API)
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution: "&copy; OpenStreetMap contributors",
        maxZoom: 18,
      }).addTo(tiles);
    }
  }, [renderMode, basemap]);

  // Mise à jour des corridors et foyers Leaflet
  useEffect(() => {
    const map = mapInstanceRef.current;
    const grp = layerGroupRef.current;
    if (renderMode !== "leaflet" || !map || !grp) return;

    grp.clearLayers();

    for (const cor of corridors) {
      const line = L.polyline(cor.points as L.LatLngExpression[], {
        color: sanitizeHexColor(cor.color, "#38bdf8"),
        weight: 2.2,
        opacity: 0.65,
        dashArray: "6 6",
      });
      line.bindTooltip(cor.name, { sticky: true });
      line.addTo(grp);
    }

    for (const hp of hotspots) {
      const isActive = selectedHotspot?.name === hp.name;
      const radius = Math.min(26, 7 + Math.sqrt(hp.articles_count) * 4.5);
      const fill = hp.urgent_count > 0 ? "#ef4444" : sanitizeHexColor(hp.color, "#38bdf8");

      const circle = L.circleMarker([hp.lat, hp.lon], {
        radius: isActive ? radius + 3 : radius,
        color: isActive ? "#ffffff" : fill,
        weight: isActive ? 2.5 : 1.5,
        fillColor: fill,
        fillOpacity: hp.urgent_count > 0 ? 0.55 : 0.4,
      });

      circle.bindTooltip(
        `<strong>${hp.name}</strong> (${hp.country}) — ${hp.articles_count} dépêche(s)${hp.urgent_count ? ` • ${hp.urgent_count} urgente(s)` : ""}`,
        { direction: "top" }
      );
      circle.on("click", () => setSelectedName(hp.name));
      circle.addTo(grp);
    }
  }, [renderMode, hotspots, corridors, selectedHotspot?.name]);

  const handleExportSvg = () => {
    // Génère un SVG tactique autonome propre (prêt à insérer dans la Revue SDAT / Word / PPT)
    const lines = [
      `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${SVG_W} ${SVG_H}" width="${SVG_W}" height="${SVG_H}" style="background:#080d1a;font-family:system-ui,sans-serif">`,
      `<rect width="${SVG_W}" height="${SVG_H}" fill="#080d1a"/>`,
      `<text x="20" y="28" fill="#e2e8f0" font-size="14" font-weight="700">CARTE TACTIQUE SDAT — CORNE DE L'AFRIQUE &amp; MER ROUGE (${hours}h • ${hotspots.length} foyers)</text>`,
    ];
    for (const cor of corridors) {
      const pts = cor.points.map(([la, lo]) => projectToSvg(la, lo).join(",")).join(" ");
      lines.push(`<polyline points="${pts}" fill="none" stroke="${sanitizeHexColor(cor.color)}" stroke-width="2" stroke-dasharray="6 4" opacity="0.6"/>`);
    }
    for (const hp of hotspots) {
      const [x, y] = projectToSvg(hp.lat, hp.lon);
      const r = Math.min(24, 6 + Math.sqrt(hp.articles_count) * 4);
      const col = hp.urgent_count > 0 ? "#ef4444" : sanitizeHexColor(hp.color);
      const safeName = hp.name.replace(/[<>&"]/g, "");
      lines.push(`<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${r.toFixed(1)}" fill="${col}" fill-opacity="0.45" stroke="${col}" stroke-width="2"/>`);
      lines.push(`<text x="${(x + r + 4).toFixed(1)}" y="${(y + 4).toFixed(1)}" fill="#f8fafc" font-size="11" font-weight="600">${safeName} (${hp.articles_count})</text>`);
    }
    lines.push("</svg>");
    const blob = new Blob([lines.join("\n")], { type: "image/svg+xml;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `Carte_Tactique_SDAT_${hours}h.svg`;
    a.click();
    URL.revokeObjectURL(url);
    pushToast("Carte tactique SVG exportée (prête pour la Revue SDAT).", "success");
  };

  return (
    <main className="flex-1 flex flex-col min-h-0 overflow-hidden bg-slate-950">
      {/* Barre de contrôle tactique */}
      <div className="border-b border-slate-800 bg-slate-900/90 px-4 py-2.5 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <Globe2 className="h-5 w-5 text-sky-400" aria-hidden="true" />
          <div>
            <h1 className="text-sm font-extrabold text-white">Carte Tactique — Corne de l&apos;Afrique &amp; Mer Rouge</h1>
            <p className="text-[11px] text-slate-400">
              {data?.total_geolocated_articles ?? 0} dépêche(s) géolocalisée(s) sur {data?.hotspots_count ?? 0} foyer(s) • Géocodeur offline
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div role="group" aria-label="Fenêtre temporelle carte" className="flex rounded-lg border border-slate-800 bg-slate-950 p-0.5">
            {MAP_WINDOWS.map((w) => (
              <button
                key={w.hours}
                type="button"
                onClick={() => setHours(w.hours)}
                className={`rounded-md px-2.5 py-1 text-xs font-semibold ${
                  hours === w.hours ? "bg-sky-600 text-white" : "text-slate-300 hover:text-white"
                }`}
              >
                {w.label}
              </button>
            ))}
          </div>

          <select
            aria-label="Filtrer par pays ou zone"
            value={country}
            onChange={(e) => setCountry(e.target.value)}
            className="rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1 text-xs text-slate-200"
          >
            <option value="">Toutes zones</option>
            {(data?.by_country || []).map((c) => (
              <option key={c.country} value={c.country}>
                {c.country} ({c.mentions})
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => setUrgentOnly((v) => !v)}
            aria-pressed={urgentOnly}
            className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs font-semibold ${
              urgentOnly
                ? "border-rose-500/50 bg-rose-500/20 text-rose-200"
                : "border-slate-800 bg-slate-950 text-slate-300 hover:text-white"
            }`}
          >
            <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Urgents</span>
          </button>

          <div role="group" aria-label="Fond de carte" className="inline-flex items-center rounded-lg border border-slate-700 bg-slate-950 p-0.5">
            <Layers className="h-3.5 w-3.5 text-sky-400 mx-1.5 shrink-0" aria-hidden="true" />
            {BASEMAP_OPTIONS.map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => setBasemap(opt.id)}
                className={`rounded-md px-2 py-1 text-[11px] font-semibold transition-colors ${
                  basemap === opt.id ? "bg-sky-600 text-white" : "text-slate-300 hover:text-white"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={() => backfillMut.mutate()}
            disabled={backfillMut.isPending}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs font-semibold text-slate-200 hover:bg-slate-800"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${backfillMut.isPending ? "animate-spin" : ""}`} aria-hidden="true" />
            <span>Indexer</span>
          </button>

          <button
            type="button"
            onClick={handleExportSvg}
            className="inline-flex items-center gap-1 rounded-lg bg-sky-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-sky-500"
          >
            <Download className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Exporter SVG</span>
          </button>
        </div>
      </div>

      {/* Corps : Carte + Volet latéral Foyer */}
      <div className="flex-1 flex flex-col lg:flex-row min-h-0 overflow-hidden">
        <div className="flex-1 relative min-h-[380px] bg-slate-950">
          {renderMode === "leaflet" ? (
            <div ref={mapDivRef} className="h-full w-full z-10" />
          ) : (
            <div className="h-full w-full flex items-center justify-center p-4 overflow-auto">
              <svg
                ref={svgRef}
                viewBox={`0 0 ${SVG_W} ${SVG_H}`}
                className="w-full h-full max-h-[680px] rounded-xl border border-slate-800 bg-slate-950"
              >
                {/* Grille tactique */}
                {Array.from({ length: 8 }).map((_, i) => (
                  <line
                    key={`v-${i}`}
                    x1={(SVG_W / 8) * i}
                    y1={0}
                    x2={(SVG_W / 8) * i}
                    y2={SVG_H}
                    stroke="#1e293b"
                    strokeWidth="0.6"
                  />
                ))}
                {Array.from({ length: 6 }).map((_, i) => (
                  <line
                    key={`h-${i}`}
                    x1={0}
                    y1={(SVG_H / 6) * i}
                    x2={SVG_W}
                    y2={(SVG_H / 6) * i}
                    stroke="#1e293b"
                    strokeWidth="0.6"
                  />
                ))}
                {/* Corridors stratégiques */}
                {corridors.map((cor) => (
                  <polyline
                    key={cor.id}
                    points={cor.points.map(([la, lo]) => projectToSvg(la, lo).join(",")).join(" ")}
                    fill="none"
                    stroke={sanitizeHexColor(cor.color)}
                    strokeWidth="2.2"
                    strokeDasharray="6 4"
                    opacity="0.65"
                  />
                ))}
                {/* Foyers géolocalisés */}
                {hotspots.map((hp) => {
                  const [x, y] = projectToSvg(hp.lat, hp.lon);
                  const r = Math.min(24, 6 + Math.sqrt(hp.articles_count) * 4.2);
                  const active = selectedHotspot?.name === hp.name;
                  const col = hp.urgent_count > 0 ? "#ef4444" : sanitizeHexColor(hp.color);
                  return (
                    <g
                      key={hp.name}
                      onClick={() => setSelectedName(hp.name)}
                      className="cursor-pointer"
                    >
                      <circle
                        cx={x}
                        cy={y}
                        r={active ? r + 3 : r}
                        fill={col}
                        fillOpacity={0.45}
                        stroke={active ? "#ffffff" : col}
                        strokeWidth={active ? 2.5 : 1.5}
                      />
                      <text x={x + r + 5} y={y + 4} fill="#e2e8f0" fontSize="11" fontWeight="600">
                        {hp.name} ({hp.articles_count})
                      </text>
                    </g>
                  );
                })}
              </svg>
            </div>
          )}

          {/* Légende flottante */}
          <div className="pointer-events-none absolute bottom-3 left-3 z-[400] rounded-xl border border-slate-800 bg-slate-950/90 px-3 py-2 text-[11px] text-slate-300 backdrop-blur space-y-1">
            <div className="flex items-center gap-2">
              <span className="h-2.5 w-2.5 rounded-full bg-rose-500" />
              <span>Foyer avec dépêche(s) urgente(s)</span>
            </div>
            <div className="flex items-center gap-2">
              <span className="h-2.5 w-2.5 rounded-full bg-sky-400" />
              <span>Activité géopolitique suivie</span>
            </div>
            <div className="flex items-center gap-2">
              <span className="h-0.5 w-4 border-t-2 border-dashed border-sky-400" />
              <span>Corridors stratégiques (Djibouti–Addis, Mer Rouge)</span>
            </div>
          </div>
        </div>

        {/* Volet latéral droit : Liste des foyers & dépêches localisées */}
        <aside className="w-full lg:w-[400px] shrink-0 border-t lg:border-t-0 lg:border-l border-slate-800 bg-slate-900/70 flex flex-col overflow-hidden">
          <div className="p-3 border-b border-slate-800">
            <h2 className="text-xs font-bold uppercase tracking-wider text-slate-400 mb-2">
              Foyers actifs ({hotspots.length})
            </h2>
            <div className="flex flex-wrap gap-1.5 max-h-28 overflow-y-auto">
              {hotspots.map((hp) => {
                const active = selectedHotspot?.name === hp.name;
                return (
                  <button
                    key={hp.name}
                    type="button"
                    onClick={() => setSelectedName(hp.name)}
                    className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold transition-colors ${
                      active
                        ? "bg-sky-600 text-white"
                        : hp.urgent_count > 0
                          ? "border border-rose-500/40 bg-rose-500/15 text-rose-200 hover:bg-rose-500/25"
                          : "border border-slate-700 bg-slate-950 text-slate-300 hover:border-sky-500"
                    }`}
                  >
                    <MapPin className="h-3 w-3 shrink-0" aria-hidden="true" />
                    <span>{hp.name}</span>
                    <span className="opacity-75">({hp.articles_count})</span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="flex-1 overflow-y-auto p-3.5 space-y-2.5">
            {!selectedHotspot ? (
              <p className="text-xs text-slate-400 text-center py-8">
                Aucun foyer géolocalisé sur cette fenêtre. Cliquez sur « Indexer » ou élargissez à 7j / 30j.
              </p>
            ) : (
              <>
                <div className="rounded-xl border border-slate-800 bg-slate-950/90 p-3">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-sm font-extrabold text-white">{selectedHotspot.name}</h3>
                    <span className="rounded-md bg-slate-800 px-2 py-0.5 text-[10px] font-bold uppercase text-sky-300">
                      {selectedHotspot.country}
                    </span>
                  </div>
                  <div className="mt-1.5 flex items-center gap-3 text-[11px] text-slate-400">
                    <span>{selectedHotspot.articles_count} dépêche(s)</span>
                    {selectedHotspot.urgent_count > 0 && (
                      <span className="inline-flex items-center gap-1 text-rose-300 font-semibold">
                        <Flame className="h-3 w-3" aria-hidden="true" />
                        {selectedHotspot.urgent_count} urgente(s)
                      </span>
                    )}
                    <span>
                      {selectedHotspot.lat.toFixed(2)}°N, {selectedHotspot.lon.toFixed(2)}°E
                    </span>
                  </div>
                </div>

                <ul className="space-y-2">
                  {selectedHotspot.articles.map((art) => (
                    <li key={art.id}>
                      <button
                        type="button"
                        onClick={() => {
                          setActiveSection("desk");
                          selectArticle(art.id);
                        }}
                        className="w-full text-left rounded-xl border border-slate-800 bg-slate-950/70 p-3 hover:border-sky-500/60 transition-colors"
                      >
                        <div className="flex items-center justify-between gap-2 text-[10px] text-slate-400 mb-1">
                          <span className="font-semibold text-sky-300 truncate">{art.source_name}</span>
                          <span>{formatRelativeTime(art.published_at)}</span>
                        </div>
                        <p className="text-xs font-semibold text-slate-100 leading-snug">{art.title}</p>
                        <div className="mt-1.5 flex items-center gap-1.5">
                          {art.is_urgent && (
                            <span className="rounded bg-rose-500/20 px-1.5 py-0.5 text-[10px] font-bold text-rose-300">
                              URGENT
                            </span>
                          )}
                          {art.reliability_score && (
                            <span className="rounded bg-blue-900/80 px-1.5 py-0.5 text-[10px] font-bold text-blue-200">
                              OTAN {art.reliability_score}
                            </span>
                          )}
                        </div>
                      </button>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </div>
        </aside>
      </div>
    </main>
  );
}
