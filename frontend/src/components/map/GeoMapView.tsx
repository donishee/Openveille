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
const SVG_BOUNDS = { minLon: 24, maxLon: 57, minLat: -5, maxLat: 31 };
const SVG_W = 880;
const SVG_H = 560;

// Contours terrestres 100 % offline (lat, lon) : Corne de l'Afrique, Mer Rouge, Péninsule Arabique, Socotra
const AFRICA_HORN_POLY: Array<[number, number]> = [
  [31.0, 24.0],
  [31.0, 32.5],
  [29.8, 32.5],
  [27.8, 33.8],
  [24.0, 35.5],
  [22.0, 36.8],
  [19.6, 37.3], // Port-Soudan
  [18.0, 38.5],
  [15.6, 39.5], // Massawa
  [13.0, 42.7], // Assab
  [12.6, 43.3], // Obock / Bab-el-Mandeb
  [11.6, 43.15], // Djibouti
  [11.4, 43.45], // Loyada / Zeila
  [10.4, 45.0], // Berbera
  [11.3, 49.2], // Bosaso
  [11.8, 51.3], // Cap Guardafui
  [9.5, 50.8],
  [6.0, 48.9],
  [2.0, 45.3], // Mogadiscio
  [-0.4, 42.5], // Kismayo
  [-1.7, 41.5],
  [-4.0, 39.7], // Mombasa
  [-5.0, 39.1],
  [-5.0, 24.0],
];

const ARABIA_POLY: Array<[number, number]> = [
  [31.0, 34.5],
  [29.5, 35.0], // Aqaba
  [28.0, 34.8],
  [24.1, 38.0], // Yanbu
  [21.5, 39.1], // Djeddah
  [16.9, 42.5], // Jizan
  [14.8, 42.95], // Hodeïda
  [13.3, 43.25], // Mokha
  [12.68, 43.46], // Bab-el-Mandeb (Yémen)
  [12.8, 45.0], // Aden
  [14.5, 49.1], // Mukalla
  [16.6, 53.1], // Salalah
  [19.5, 57.0],
  [22.5, 57.0],
  [24.5, 55.2],
  [25.5, 55.5],
  [24.0, 51.6],
  [26.5, 50.0],
  [29.4, 48.0],
  [31.0, 48.5],
];

const SOCOTRA_POLY: Array<[number, number]> = [
  [12.7, 53.3],
  [12.65, 54.5],
  [12.3, 54.3],
  [12.35, 53.4],
];

const SVG_GEO_LABELS: Array<{ label: string; lat: number; lon: number; isSea?: boolean }> = [
  { label: "MER ROUGE", lat: 20.5, lon: 38.0, isSea: true },
  { label: "GOLFE D'ADEN", lat: 12.2, lon: 47.4, isSea: true },
  { label: "OCÉAN INDIEN", lat: 4.5, lon: 52.0, isSea: true },
  { label: "SOUDAN", lat: 15.8, lon: 30.2 },
  { label: "ÉGYPTE", lat: 26.8, lon: 29.8 },
  { label: "ÉRYTHRÉE", lat: 15.2, lon: 38.6 },
  { label: "ÉTHIOPIE", lat: 8.6, lon: 39.2 },
  { label: "DJIBOUTI", lat: 11.75, lon: 42.45 },
  { label: "SOMALIE", lat: 5.5, lon: 46.2 },
  { label: "KENYA", lat: 0.6, lon: 37.5 },
  { label: "YÉMEN", lat: 15.4, lon: 46.4 },
  { label: "ARABIE SAOUDITE", lat: 23.6, lon: 44.8 },
  { label: "OMAN", lat: 20.4, lon: 55.2 },
];

function projectToSvg(lat: number, lon: number): [number, number] {
  const x = ((lon - SVG_BOUNDS.minLon) / (SVG_BOUNDS.maxLon - SVG_BOUNDS.minLon)) * SVG_W;
  const y = ((SVG_BOUNDS.maxLat - lat) / (SVG_BOUNDS.maxLat - SVG_BOUNDS.minLat)) * SVG_H;
  return [Math.max(16, Math.min(SVG_W - 16, x)), Math.max(16, Math.min(SVG_H - 16, y))];
}

function polyToSvgPoints(poly: Array<[number, number]>): string {
  return poly.map(([la, lo]) => projectToSvg(la, lo).map((n) => n.toFixed(1)).join(",")).join(" ");
}

/** Calcule des positions d'étiquettes lisibles sans chevauchement ni coupure sur le bord droit. */
function layoutSvgLabels(hotspots: GeoHotspot[]): Map<string, { lx: number; ly: number; anchor: "start" | "end"; needsLeader: boolean }> {
  const placed: Array<{ x1: number; y1: number; x2: number; y2: number }> = [];
  const result = new Map<string, { lx: number; ly: number; anchor: "start" | "end"; needsLeader: boolean }>();

  // Trier par importance décroissante pour placer d'abord les foyers majeurs
  const sorted = [...hotspots].sort((a, b) => b.articles_count - a.articles_count);

  for (const hp of sorted) {
    const [x, y] = projectToSvg(hp.lat, hp.lon);
    const r = Math.min(22, 6 + Math.sqrt(hp.articles_count) * 4.0);
    const textW = Math.min(180, (hp.name.length + 6) * 6.4);
    const textH = 14;
    const preferLeft = x > SVG_W - textW - 28;

    const candidates: Array<{ dx: number; dy: number; anchor: "start" | "end" }> = preferLeft
      ? [
          { dx: -(r + 6), dy: 4, anchor: "end" },
          { dx: -(r + 6), dy: -12, anchor: "end" },
          { dx: -(r + 6), dy: 18, anchor: "end" },
          { dx: -(r + 6), dy: -26, anchor: "end" },
          { dx: -(r + 6), dy: 32, anchor: "end" },
        ]
      : [
          { dx: r + 6, dy: 4, anchor: "start" },
          { dx: r + 6, dy: -12, anchor: "start" },
          { dx: r + 6, dy: 18, anchor: "start" },
          { dx: -(r + 6), dy: 4, anchor: "end" },
          { dx: -(r + 6), dy: -14, anchor: "end" },
          { dx: r + 6, dy: -26, anchor: "start" },
          { dx: r + 6, dy: 32, anchor: "start" },
          { dx: -(r + 6), dy: 20, anchor: "end" },
          { dx: r + 14, dy: -40, anchor: "start" },
          { dx: r + 14, dy: 44, anchor: "start" },
        ];

    let chosen = candidates[0];
    for (const cand of candidates) {
      const lx = x + cand.dx;
      const ly = Math.max(16, Math.min(SVG_H - 12, y + cand.dy));
      const x1 = cand.anchor === "start" ? lx : lx - textW;
      const x2 = cand.anchor === "start" ? lx + textW : lx;
      const y1 = ly - textH + 2;
      const y2 = ly + 3;
      if (x1 < 6 || x2 > SVG_W - 6) continue;
      const overlaps = placed.some((b) => !(x2 < b.x1 || x1 > b.x2 || y2 < b.y1 || y1 > b.y2));
      if (!overlaps) {
        chosen = cand;
        placed.push({ x1, y1, x2, y2 });
        break;
      }
    }

    const lx = x + chosen.dx;
    const ly = Math.max(16, Math.min(SVG_H - 12, y + chosen.dy));
    const needsLeader = Math.abs(ly - y) > 14 || Math.abs(lx - x) > r + 10;
    result.set(hp.name, { lx, ly, anchor: chosen.anchor, needsLeader });
  }
  return result;
}

type BasemapMode = "dark" | "satellite" | "topo" | "svg";

const BASEMAP_OPTIONS: Array<{ id: BasemapMode; label: string }> = [
  { id: "dark", label: "Tactique Sombre" },
  { id: "satellite", label: "Satellite" },
  { id: "topo", label: "Topographique" },
  { id: "svg", label: "SVG Offline" },
];

export function GeoMapView() {
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const selectArticle = useDeskStore((s) => s.selectArticle);
  const sovereignStrictMode = useDeskStore((s) => s.sovereignStrictMode);
  const pushToast = useDeskStore((s) => s.pushToast);

  const [hours, setHours] = useState(48);
  const [country, setCountry] = useState("");
  const [urgentOnly, setUrgentOnly] = useState(false);
  const [basemap, setBasemap] = useState<BasemapMode>(sovereignStrictMode ? "svg" : "dark");
  const [selectedName, setSelectedName] = useState<string | null>(null);

  useEffect(() => {
    if (sovereignStrictMode && basemap !== "svg") {
      setBasemap("svg");
    }
  }, [sovereignStrictMode, basemap]);

  const effectiveBasemap: BasemapMode = sovereignStrictMode ? "svg" : basemap;
  const renderMode = effectiveBasemap === "svg" ? "svg" : "leaflet";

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
  const svgLabelLayout = useMemo(() => layoutSvgLabels(hotspots), [hotspots]);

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
    } else if (basemap === "topo") {
      // Esri World Topo Map (relief, frontières, routes et villes — 0 clé API, 0 blocage localhost/LAN)
      L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
        {
          attribution: "Tiles &copy; Esri &mdash; Esri, Garmin, USGS, OpenStreetMap",
          maxZoom: 17,
        }
      ).addTo(tiles);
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
    // Génère un SVG tactique autonome complet avec contours terrestres (prêt pour la Revue SDAT / Word / PPT)
    const lines = [
      `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${SVG_W} ${SVG_H}" width="${SVG_W}" height="${SVG_H}" style="background:#071324;font-family:system-ui,sans-serif">`,
      `<rect width="${SVG_W}" height="${SVG_H}" fill="#071324"/>`,
      `<polygon points="${polyToSvgPoints(AFRICA_HORN_POLY)}" fill="#132238" stroke="#334155" stroke-width="1.3"/>`,
      `<polygon points="${polyToSvgPoints(ARABIA_POLY)}" fill="#132238" stroke="#334155" stroke-width="1.3"/>`,
      `<polygon points="${polyToSvgPoints(SOCOTRA_POLY)}" fill="#132238" stroke="#334155" stroke-width="1.1"/>`,
    ];
    for (const g of SVG_GEO_LABELS) {
      const [gx, gy] = projectToSvg(g.lat, g.lon);
      lines.push(
        `<text x="${gx.toFixed(1)}" y="${gy.toFixed(1)}" text-anchor="middle" fill="${g.isSea ? "#38bdf8" : "#64748b"}" fill-opacity="${g.isSea ? "0.45" : "0.65"}" font-size="${g.isSea ? "10" : "9"}" font-weight="700" letter-spacing="1.5">${g.label}</text>`
      );
    }
    lines.push(
      `<text x="18" y="26" fill="#e2e8f0" font-size="13" font-weight="700">CARTE TACTIQUE SDAT — CORNE DE L'AFRIQUE &amp; MER ROUGE (${hours}h • ${hotspots.length} foyers)</text>`
    );
    for (const cor of corridors) {
      const pts = cor.points.map(([la, lo]) => projectToSvg(la, lo).map((n) => n.toFixed(1)).join(",")).join(" ");
      lines.push(`<polyline points="${pts}" fill="none" stroke="${sanitizeHexColor(cor.color)}" stroke-width="2" stroke-dasharray="6 4" opacity="0.7"/>`);
    }
    for (const hp of hotspots) {
      const [x, y] = projectToSvg(hp.lat, hp.lon);
      const r = Math.min(22, 6 + Math.sqrt(hp.articles_count) * 4);
      const col = hp.urgent_count > 0 ? "#ef4444" : sanitizeHexColor(hp.color);
      const safeName = hp.name.replace(/[<>&"]/g, "");
      const lbl = svgLabelLayout.get(hp.name);
      lines.push(`<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${r.toFixed(1)}" fill="${col}" fill-opacity="0.45" stroke="${col}" stroke-width="2"/>`);
      if (lbl) {
        if (lbl.needsLeader) {
          lines.push(`<line x1="${x.toFixed(1)}" y1="${y.toFixed(1)}" x2="${lbl.lx.toFixed(1)}" y2="${(lbl.ly - 3).toFixed(1)}" stroke="#94a3b8" stroke-width="0.8" stroke-dasharray="2 2"/>`);
        }
        lines.push(`<text x="${lbl.lx.toFixed(1)}" y="${lbl.ly.toFixed(1)}" text-anchor="${lbl.anchor}" fill="#f8fafc" font-size="10.5" font-weight="600">${safeName} (${hp.articles_count})</text>`);
      }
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
            {BASEMAP_OPTIONS.map((opt) => {
              const blocked = sovereignStrictMode && opt.id !== "svg";
              return (
                <button
                  key={opt.id}
                  type="button"
                  disabled={blocked}
                  title={blocked ? "Désactivé en Mode Souverain Strict (zéro requête tuile externe)" : undefined}
                  onClick={() => setBasemap(opt.id)}
                  className={`rounded-md px-2 py-1 text-[11px] font-semibold transition-colors disabled:opacity-35 disabled:cursor-not-allowed ${
                    effectiveBasemap === opt.id ? "bg-sky-600 text-white" : "text-slate-300 hover:text-white"
                  }`}
                >
                  {opt.label}
                </button>
              );
            })}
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
                className="w-full h-full max-h-[680px] rounded-xl border border-slate-800 bg-[#071324]"
              >
                {/* Fond océanique & grille tactique lat/lon */}
                <rect width={SVG_W} height={SVG_H} fill="#071324" />
                {Array.from({ length: 8 }).map((_, i) => (
                  <line
                    key={`v-${i}`}
                    x1={(SVG_W / 8) * i}
                    y1={0}
                    x2={(SVG_W / 8) * i}
                    y2={SVG_H}
                    stroke="#1e293b"
                    strokeWidth="0.55"
                    strokeOpacity="0.65"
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
                    strokeWidth="0.55"
                    strokeOpacity="0.65"
                  />
                ))}

                {/* Contours géographiques 100 % offline (Corne de l'Afrique, Mer Rouge, Péninsule Arabique, Socotra) */}
                <polygon
                  points={polyToSvgPoints(AFRICA_HORN_POLY)}
                  fill="#132238"
                  stroke="#334155"
                  strokeWidth="1.3"
                />
                <polygon
                  points={polyToSvgPoints(ARABIA_POLY)}
                  fill="#132238"
                  stroke="#334155"
                  strokeWidth="1.3"
                />
                <polygon
                  points={polyToSvgPoints(SOCOTRA_POLY)}
                  fill="#132238"
                  stroke="#334155"
                  strokeWidth="1.1"
                />

                {/* Repères pays & zones maritimes */}
                {SVG_GEO_LABELS.map((g) => {
                  const [gx, gy] = projectToSvg(g.lat, g.lon);
                  return (
                    <text
                      key={g.label}
                      x={gx}
                      y={gy}
                      textAnchor="middle"
                      fill={g.isSea ? "#38bdf8" : "#64748b"}
                      fillOpacity={g.isSea ? 0.45 : 0.68}
                      fontSize={g.isSea ? "10" : "9"}
                      fontWeight="700"
                      letterSpacing="1.5"
                      className="pointer-events-none select-none"
                    >
                      {g.label}
                    </text>
                  );
                })}

                {/* Corridors stratégiques */}
                {corridors.map((cor) => (
                  <polyline
                    key={cor.id}
                    points={cor.points.map(([la, lo]) => projectToSvg(la, lo).join(",")).join(" ")}
                    fill="none"
                    stroke={sanitizeHexColor(cor.color)}
                    strokeWidth="2.2"
                    strokeDasharray="6 4"
                    opacity="0.72"
                  />
                ))}

                {/* Foyers géolocalisés avec placement d'étiquettes anti-chevauchement */}
                {hotspots.map((hp) => {
                  const [x, y] = projectToSvg(hp.lat, hp.lon);
                  const r = Math.min(22, 6 + Math.sqrt(hp.articles_count) * 4.0);
                  const active = selectedHotspot?.name === hp.name;
                  const col = hp.urgent_count > 0 ? "#ef4444" : sanitizeHexColor(hp.color);
                  const lbl = svgLabelLayout.get(hp.name);
                  return (
                    <g
                      key={hp.name}
                      onClick={() => setSelectedName(hp.name)}
                      className="cursor-pointer"
                    >
                      <title>{`${hp.name} (${hp.country}) — ${hp.articles_count} dépêche(s)`}</title>
                      {lbl?.needsLeader && (
                        <line
                          x1={x}
                          y1={y}
                          x2={lbl.lx}
                          y2={lbl.ly - 3}
                          stroke="#94a3b8"
                          strokeWidth="0.8"
                          strokeDasharray="2 2"
                          opacity="0.7"
                        />
                      )}
                      <circle
                        cx={x}
                        cy={y}
                        r={active ? r + 3 : r}
                        fill={col}
                        fillOpacity={active ? 0.65 : 0.45}
                        stroke={active ? "#ffffff" : col}
                        strokeWidth={active ? 2.5 : 1.5}
                      />
                      {lbl && (
                        <text
                          x={lbl.lx}
                          y={lbl.ly}
                          textAnchor={lbl.anchor}
                          fill={active ? "#ffffff" : "#e2e8f0"}
                          fontSize="10.5"
                          fontWeight={active ? "700" : "600"}
                          style={{ paintOrder: "stroke", stroke: "#071324", strokeWidth: "3px", strokeLinejoin: "round" }}
                        >
                          {hp.name} ({hp.articles_count})
                        </text>
                      )}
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
