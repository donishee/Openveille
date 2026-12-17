/* Service Worker OpenVeille SDAT V6.3 — Sobre & sécurisé pour le renseignement.
 * - Cache-First uniquement sur les bundles statiques hashés (/assets/*, /icons/*)
 * - Network-First sur la navigation principale (avec message hors-ligne clair)
 * - EXCLUSION STRICTE du cache pour toutes les données sensibles :
 *   /api/cases/*, /api/audit-logs, /api/notifications/*, /api/actor/*, /api/bulletin/*,
 *   /api/reports/*, toutes requêtes non-GET, et tuiles externes.
 */

const CACHE_VERSION = "openveille-static-v6.3.0";

const SENSITIVE_API_PREFIXES = [
  "/api/cases",
  "/api/audit-logs",
  "/api/notifications",
  "/api/actor",
  "/api/bulletin",
  "/api/reports",
  "/api/admin",
  "/api/ai",
  "/api/translation",
  "/api/purge",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_VERSION).then((cache) => cache.addAll(["/icons/icon-192.png", "/icons/icon-512.png"]).catch(() => {}))
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE_VERSION).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "CLEAR_OPENVEILLE_CACHE") {
    event.waitUntil(
      caches.keys().then((keys) => Promise.all(keys.map((k) => caches.delete(k))))
    );
  }
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;

  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // Exclusion stricte de toute route sensible ou API d'exploitation
  if (SENSITIVE_API_PREFIXES.some((prefix) => url.pathname.startsWith(prefix))) {
    return;
  }

  // Bundles Vite hashés & icônes : Cache-First
  if (url.pathname.startsWith("/assets/") || url.pathname.startsWith("/icons/")) {
    event.respondWith(
      caches.match(req).then((cached) => {
        if (cached) return cached;
        return fetch(req).then((resp) => {
          if (resp && resp.status === 200) {
            const copy = resp.clone();
            caches.open(CACHE_VERSION).then((cache) => cache.put(req, copy));
          }
          return resp;
        });
      })
    );
    return;
  }

  // Navigation SPA : Network-First avec page de secours hors-ligne claire
  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req).catch(
        () =>
          new Response(
            `<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>OpenVeille SDAT — Hors ligne</title><style>body{background:#020617;color:#e2e8f0;font-family:system-ui,sans-serif;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;padding:24px;text-align:center}.card{max-width:420px;background:#0f172a;border:1px solid #1e293b;border-radius:14px;padding:24px}h1{font-size:18px;color:#38bdf8;margin:0 0 8px}p{font-size:13px;color:#94a3b8;line-height:1.5}button{margin-top:14px;background:#0284c7;color:#fff;border:none;border-radius:8px;padding:10px 16px;font-weight:700;cursor:pointer}</style></head><body><div class="card"><h1>Connexion au serveur SDAT interrompue</h1><p>Vérifiez votre connexion au réseau local du service puis réessayez. Aucune donnée sensible n'est stockée hors-ligne sur cet appareil.</p><button onclick="location.reload()">Réessayer</button></div></body></html>`,
            { status: 503, headers: { "Content-Type": "text/html; charset=utf-8" } }
          )
      )
    );
  }
});
