"""
Module central de sécurité OpenVeille V6 :
- Protection Anti-SSRF unifiée (bloque IP privées, loopback, link-local, metadata cloud,
  multicast, IPv4-mapped ET plage Tailscale/CGNAT 100.64.0.0/10 via `not ip.is_global`)
- Client HTTP asynchrone sécurisé (`safe_fetch`) avec validation manuelle de chaque redirection,
  streaming borné anti-DoS/OOM et vérification TLS active par défaut (`verify=True`)
- Validateurs stricts (URLs, couleurs hexadécimales, cotations OTAN STANAG 2022, handles Telegram)
- Middleware d'en-têtes de sécurité HTTP (CSP, X-Frame-Options, nosniff, Referrer-Policy)
"""

import asyncio
import ipaddress
import logging
import re
import socket
import urllib.parse
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

import httpx
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.config import get_settings

logger = logging.getLogger("openveille.security")

# Plage CGNAT / Tailscale (RFC 6598) explicitement surveillée en plus de `not ip.is_global`
TAILSCALE_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")

HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
NATO_SCORE_RE = re.compile(r"^[A-F][1-6]$")
TELEGRAM_HANDLE_RE = re.compile(r"^[a-zA-Z0-9_]{3,64}$")

TRACKING_QUERY_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "utm_id",
    "fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "ref", "ref_src",
    "ocid", "cmpid", "guccounter", "guce_referrer", "guce_referrer_sig",
}

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class SSRFError(ValueError):
    """Levée lorsqu'une URL cible une ressource interne, non publique ou un schéma interdit."""


class PayloadTooLargeError(ValueError):
    """Levée lorsque la réponse distante dépasse la limite anti-DoS autorisée."""


@dataclass
class SafeFetchResult:
    url: str
    status_code: int
    headers: Dict[str, str]
    content: bytes
    content_type: str = ""

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")


def is_ip_public_and_safe(ip_str: str) -> bool:
    """
    Vérifie qu'une adresse IP est strictement routable sur l'Internet public.
    Rejette loopback, RFC 1918, link-local (169.254.169.254), Tailscale/CGNAT (100.64.0.0/10),
    multicast, reserved, unspecified, et les adresses IPv6 mappées vers des IPv4 privées.
    """
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False

    # Dépaqueter les adresses IPv4-mapped IPv6 (ex: ::ffff:127.0.0.1 ou ::ffff:100.64.0.1)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped

    if isinstance(ip, ipaddress.IPv4Address) and ip in TAILSCALE_CGNAT_NET:
        return False

    if (
        not ip.is_global
        or ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return False

    return True


def _validate_url_syntax(url: str) -> Tuple[str, str, int]:
    """Valide schéma http/https et extrait (url_clean, hostname, port)."""
    if not url or not isinstance(url, str):
        raise SSRFError("URL vide ou invalide.")

    clean = url.strip()
    if len(clean) > 4096:
        raise SSRFError("URL excessivement longue.")

    parsed = urllib.parse.urlparse(clean)
    if parsed.scheme.lower() not in ("http", "https"):
        raise SSRFError(f"Schéma interdit : {parsed.scheme!r}")

    host = parsed.hostname
    if not host:
        raise SSRFError("Hôte manquant dans l'URL.")

    host_l = host.lower().rstrip(".")
    if host_l in ("localhost", "127.0.0.1", "::1", "0.0.0.0", "metadata.google.internal") or host_l.endswith(
        (".local", ".internal", ".localhost", ".ts.net")
    ):
        raise SSRFError(f"Hôte local ou privé interdit : {host}")

    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    if port not in (80, 443, 8080, 8443):
        raise SSRFError(f"Port sortant non autorisé : {port}")

    return clean, host, port


def is_safe_external_url_sync(url: str) -> bool:
    """Validation synchrone Anti-SSRF (à utiliser hors boucle événementielle ou en helper)."""
    try:
        _, host, port = _validate_url_syntax(url)
        # Si l'hôte est déjà un littéral IP, pas besoin de DNS
        try:
            return is_ip_public_and_safe(host)
        except ValueError:
            pass

        addr_infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        if not addr_infos:
            return False
        for info in addr_infos:
            if not is_ip_public_and_safe(info[4][0]):
                return False
        return True
    except Exception:
        return False


async def validate_external_url(url: str) -> str:
    """
    Validation asynchrone non-bloquante Anti-SSRF :
    vérifie syntaxe, schéma, port, résolution DNS et caractères strictement publics des IP.
    """
    clean, host, port = _validate_url_syntax(url)

    # Vérification immédiate si littéral IP
    try:
        ipaddress.ip_address(host)
        if not is_ip_public_and_safe(host):
            raise SSRFError(f"Adresse IP non publique refusée : {host}")
        return clean
    except ValueError:
        pass

    loop = asyncio.get_running_loop()
    try:
        addr_infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise SSRFError(f"Résolution DNS impossible pour {host}: {exc}") from exc

    if not addr_infos:
        raise SSRFError(f"Aucune adresse IP résolue pour {host}")

    for info in addr_infos:
        ip_str = info[4][0]
        if not is_ip_public_and_safe(ip_str):
            raise SSRFError(f"Adresse IP interne/privée/Tailscale refusée ({ip_str}) pour {host}")

    return clean


def normalize_http_url(raw_url: Optional[str]) -> str:
    """
    Normalise une URL HTTP(S) pour la déduplication et l'affichage sûr :
    - rejette tout schéma autre que http/https (renvoie '' si dangereux)
    - retire les paramètres de tracking (utm_*, fbclid, gclid...) et le fragment
    """
    if not raw_url or not isinstance(raw_url, str):
        return ""
    clean = raw_url.strip()
    try:
        parsed = urllib.parse.urlparse(clean)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            return ""
        query_items = urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
        filtered = [
            (k, v)
            for k, v in query_items
            if k.lower() not in TRACKING_QUERY_PARAMS and not k.lower().startswith("utm_")
        ]
        new_query = urllib.parse.urlencode(filtered, doseq=True)
        path = parsed.path.rstrip("/") or "/"
        normalized = urllib.parse.urlunparse((
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            path,
            "",
            new_query,
            "",
        ))
        return normalized
    except Exception:
        return ""


def sanitize_safe_href(raw_url: Optional[str]) -> str:
    """Garantit qu'un lien destiné au HTML/UI utilise strictement http:// ou https://."""
    if not raw_url or not isinstance(raw_url, str):
        return "#"
    clean = raw_url.strip()
    try:
        parsed = urllib.parse.urlparse(clean)
        if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
            return clean
    except Exception:
        pass
    return "#"


def sanitize_hex_color(color: Optional[str], default: str = "#3b82f6") -> str:
    """Valide strictement une couleur hexadécimale #RRGGBB pour empêcher toute injection CSS."""
    if not color or not isinstance(color, str):
        return default
    c = color.strip()
    if HEX_COLOR_RE.match(c):
        return c.lower()
    # Accepter #RGB court et étendre en #RRGGBB
    if re.match(r"^#[0-9a-fA-F]{3}$", c):
        return f"#{c[1]*2}{c[2]*2}{c[3]*2}".lower()
    return default


def normalize_nato_score(raw: Optional[str]) -> str:
    """
    Normalise toute cotation OTAN STANAG 2022 vers le code canonique court ('A1'..'F6').
    Exemple : 'A1 - Confirmé' -> 'A1', 'b2' -> 'B2', '' -> ''.
    """
    if not raw or not isinstance(raw, str):
        return ""
    trimmed = raw.strip().upper()
    if not trimmed:
        return ""
    match = re.match(r"^([A-F][1-6])(?:\b|\s|-|$)", trimmed)
    if match:
        return match.group(1)
    return ""


def normalize_source_grade(raw: Optional[str]) -> str:
    """Normalise une note de fiabilité de source OTAN ('A'..'F' ou '')."""
    if not raw or not isinstance(raw, str):
        return ""
    c = raw.strip().upper()[:1]
    return c if c in ("A", "B", "C", "D", "E", "F") else ""


def get_request_actor(request: Request) -> Dict[str, str]:
    """
    Identifie l'analyste SDAT sans jamais imposer d'écran de login :
    1. En-tête Tailscale automatique (`Tailscale-User-Name` / `Tailscale-User-Login`) si `tailscale serve` est actif.
    2. Sinon, profil léger choisi dans le navigateur (`X-SDAT-Analyst` + `X-SDAT-Role`).
    3. Fallback par défaut : Analyste SDAT.
    """
    ts_name = urllib.parse.unquote((request.headers.get("tailscale-user-name") or "").strip())
    ts_login = urllib.parse.unquote((request.headers.get("tailscale-user-login") or "").strip())
    custom_actor = urllib.parse.unquote((request.headers.get("x-sdat-analyst") or "").strip())
    custom_role = (request.headers.get("x-sdat-role") or "analyst").strip().lower()

    actor = ts_name or ts_login or custom_actor or "Analyste SDAT"
    actor = re.sub(r"[\r\n\t<>]", "", actor)[:60] or "Analyste SDAT"
    role = custom_role if custom_role in ("analyst", "chief") else "analyst"
    via_tailscale = bool(ts_name or ts_login)
    return {
        "actor": actor,
        "role": role,
        "via_tailscale": "true" if via_tailscale else "false",
    }


def sanitize_telegram_handle(raw: str) -> str:
    """Nettoie et valide un identifiant de canal Telegram public."""
    if not raw or not isinstance(raw, str):
        raise ValueError("Identifiant de canal Telegram vide.")
    handle = raw.strip()
    handle = re.sub(r"^https?://(?:t\.me|telegram\.me)/(?:s/)?", "", handle, flags=re.IGNORECASE)
    handle = handle.lstrip("@").split("/")[0].split("?")[0].strip()
    if not TELEGRAM_HANDLE_RE.match(handle):
        raise ValueError(f"Identifiant Telegram invalide : {handle!r} (3-64 caractères alphanumériques/_).")
    return handle


async def safe_fetch(
    url: str,
    *,
    method: str = "GET",
    headers: Optional[Dict[str, str]] = None,
    cookies: Optional[Dict[str, str]] = None,
    data: Optional[Dict[str, str]] = None,
    json_body: Optional[dict] = None,
    timeout: float = 12.0,
    max_bytes: Optional[int] = None,
    max_redirects: int = 5,
    use_curl_fallback: bool = False,
    verify_tls: Optional[bool] = None,
) -> SafeFetchResult:
    """
    Client HTTP asynchrone unifié avec garde-fous complets :
    - Validation Anti-SSRF sur l'URL initiale ET sur chaque saut de redirection manuel
    - Vérification TLS activée par défaut (`verify=True`)
    - Lecture en streaming plafonnée à `max_bytes` (Anti-DoS / Anti-OOM)
    - Option de secours `curl_cffi` également protégée (sans redirection aveugle + contrôle taille)
    """
    settings = get_settings()
    limit_bytes = max_bytes if max_bytes is not None else settings.max_html_bytes
    verify = (not settings.allow_insecure_tls) if verify_tls is None else verify_tls

    req_headers = {"User-Agent": DEFAULT_USER_AGENT}
    if headers:
        req_headers.update(headers)

    current_url = await validate_external_url(url)

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=min(5.0, timeout)),
            follow_redirects=False,
            verify=verify,
        ) as client:
            for _ in range(max_redirects + 1):
                async with client.stream(
                    method,
                    current_url,
                    headers=req_headers,
                    cookies=cookies,
                    data=data,
                    json=json_body,
                ) as resp:
                    if resp.status_code in (301, 302, 303, 307, 308):
                        location = resp.headers.get("location")
                        if not location:
                            break
                        next_url = urllib.parse.urljoin(current_url, location.strip())
                        current_url = await validate_external_url(next_url)
                        if resp.status_code == 303:
                            method = "GET"
                            data = None
                            json_body = None
                        continue

                    cl_header = resp.headers.get("content-length")
                    if cl_header:
                        try:
                            if int(cl_header) > limit_bytes:
                                raise PayloadTooLargeError(
                                    f"Réponse trop volumineuse ({cl_header} octets > {limit_bytes})."
                                )
                        except ValueError:
                            pass

                    chunks = []
                    total = 0
                    async for chunk in resp.aiter_bytes():
                        total += len(chunk)
                        if total > limit_bytes:
                            raise PayloadTooLargeError(
                                f"Flux interrompu : taille supérieure à {limit_bytes} octets."
                            )
                        chunks.append(chunk)

                    resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                    return SafeFetchResult(
                        url=str(resp.url),
                        status_code=resp.status_code,
                        headers=resp_headers,
                        content=b"".join(chunks),
                        content_type=resp_headers.get("content-type", ""),
                    )

            raise SSRFError(f"Trop de redirections (>{max_redirects}) pour {url}")

    except (SSRFError, PayloadTooLargeError):
        raise
    except Exception as exc:
        if not use_curl_fallback or method.upper() != "GET":
            raise
        logger.debug(f"safe_fetch httpx échoué sur {current_url}, bascule curl_cffi: {exc}")

    # Secours curl_cffi anti-WAF strictement encadré (redirections manuelles + vérification SSRF + repli HTTP/1.1)
    from curl_cffi.requests import AsyncSession

    async def _run_curl_fetch(force_http1: bool = False) -> SafeFetchResult:
        sess_kwargs: Dict[str, object] = {"impersonate": "chrome131", "verify": verify}
        if force_http1:
            from curl_cffi import CurlHttpVersion
            sess_kwargs["http_version"] = CurlHttpVersion.V1_1
        async with AsyncSession(**sess_kwargs) as session:
            hop_url = current_url
            for _ in range(max_redirects + 1):
                hop_url = await validate_external_url(hop_url)
                resp = await session.get(
                    hop_url,
                    headers=req_headers,
                    cookies=cookies,
                    timeout=timeout,
                    allow_redirects=False,
                    stream=True,
                )
                status = resp.status_code
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                if status in (301, 302, 303, 307, 308) and resp_headers.get("location"):
                    await resp.aclose()
                    hop_url = urllib.parse.urljoin(hop_url, resp_headers["location"].strip())
                    continue

                chunks = []
                total = 0
                try:
                    async for chunk in resp.aiter_content():
                        total += len(chunk)
                        if total > limit_bytes:
                            raise PayloadTooLargeError(
                                f"Flux curl_cffi interrompu : taille > {limit_bytes} octets."
                            )
                        chunks.append(chunk)
                finally:
                    await resp.aclose()

                return SafeFetchResult(
                    url=hop_url,
                    status_code=status,
                    headers=resp_headers,
                    content=b"".join(chunks),
                    content_type=resp_headers.get("content-type", ""),
                )

        raise SSRFError(f"Trop de redirections curl_cffi (>{max_redirects}) pour {url}")

    try:
        return await _run_curl_fetch(force_http1=False)
    except (SSRFError, PayloadTooLargeError):
        raise
    except Exception as exc:
        err_low = str(exc).lower()
        if "http/2" in err_low or "curl: (92)" in err_low or "protocol_error" in err_low:
            logger.debug(f"Repli HTTP/1.1 curl_cffi suite à HTTP/2 reset sur {current_url}")
            return await _run_curl_fetch(force_http1=True)
        raise


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Injecte des en-têtes de sécurité HTTP modernes sur toutes les réponses FastAPI."""

    async def dispatch(self, request: Request, call_next) -> Response:
        response: Response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")

        # CSP adaptée : autorise les styles inline nécessaires aux aperçus A4 imprimables / Recharts
        if not request.url.path.startswith(("/docs", "/redoc", "/openapi.json")):
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; "
                "img-src 'self' https: data: blob:; "
                "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                "font-src 'self' https://fonts.gstatic.com data:; "
                "script-src 'self' 'unsafe-inline'; "
                "connect-src 'self'; "
                "frame-ancestors 'self'; "
                "base-uri 'self'; "
                "form-action 'self';",
            )
        return response
