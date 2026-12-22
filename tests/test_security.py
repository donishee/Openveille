"""Tests de sécurité OpenVeille V6 : Anti-SSRF (Tailscale/RFC1918/redirections), Anti-DoS, XSS, CORS & Headers."""

import httpx
import pytest
import respx

from app.bulletin_engine import render_sdat_bulletin_html
from app.core.security import (
    PayloadTooLargeError,
    SSRFError,
    is_ip_public_and_safe,
    normalize_nato_score,
    safe_fetch,
    sanitize_hex_color,
    sanitize_safe_href,
    sanitize_telegram_handle,
    validate_external_url,
)


@pytest.mark.parametrize(
    "ip_str",
    [
        "127.0.0.1",
        "::1",
        "10.0.0.5",
        "172.16.0.10",
        "192.168.1.1",
        "169.254.169.254",
        "100.64.0.1",        # Tailscale / CGNAT RFC 6598
        "100.123.96.105",    # Tailscale mesh host
        "100.127.255.254",
        "::ffff:127.0.0.1",
        "::ffff:100.64.0.1",
        "0.0.0.0",
    ],
)
def test_ssrf_blocks_private_loopback_metadata_and_tailscale(ip_str):
    assert is_ip_public_and_safe(ip_str) is False


@pytest.mark.parametrize("ip_str", ["1.1.1.1", "8.8.8.8", "93.184.216.34"])
def test_ssrf_allows_public_ips(ip_str):
    assert is_ip_public_and_safe(ip_str) is True


@pytest.mark.asyncio
async def test_validate_external_url_blocks_schemes_and_internal_hosts():
    for bad in (
        "javascript:alert(1)",
        "file:///etc/passwd",
        "data:text/html,<script>alert(1)</script>",
        "http://localhost:8080/api/purge",
        "http://127.0.0.1:6379/",
        "http://100.123.96.105:8080/api/stats",
        "http://169.254.169.254/latest/meta-data/",
        "http://mybox.ts.net/",
    ):
        with pytest.raises(SSRFError):
            await validate_external_url(bad)


@pytest.mark.asyncio
async def test_safe_fetch_blocks_redirect_to_localhost(monkeypatch):
    async def fake_validate(url: str) -> str:
        if "127.0.0.1" in url or "100.64." in url:
            raise SSRFError(f"Blocked internal redirect: {url}")
        return url

    monkeypatch.setattr("app.core.security.validate_external_url", fake_validate)

    with respx.mock:
        respx.get("https://public.example.com/img.jpg").mock(
            return_value=httpx.Response(302, headers={"Location": "http://127.0.0.1:8080/api/stats"})
        )
        with pytest.raises(SSRFError):
            await safe_fetch("https://public.example.com/img.jpg")


@pytest.mark.asyncio
async def test_safe_fetch_enforces_max_bytes_dos_limit(monkeypatch):
    async def fake_validate(url: str) -> str:
        return url

    monkeypatch.setattr("app.core.security.validate_external_url", fake_validate)

    with respx.mock:
        respx.get("https://public.example.com/huge").mock(
            return_value=httpx.Response(200, content=b"A" * 2048)
        )
        with pytest.raises(PayloadTooLargeError):
            await safe_fetch("https://public.example.com/huge", max_bytes=512)


def test_sanitizers_href_color_nato_telegram():
    assert sanitize_safe_href("javascript:alert(1)") == "#"
    assert sanitize_safe_href("https://www.lanation.dj/article") == "https://www.lanation.dj/article"
    assert sanitize_hex_color("#ff00aa") == "#ff00aa"
    assert sanitize_hex_color("red; background:url(javascript:alert(1))") == "#3b82f6"
    assert normalize_nato_score("A1 - Confirmé") == "A1"
    assert normalize_nato_score("b2") == "B2"
    assert normalize_nato_score("INVALID") == ""
    assert sanitize_telegram_handle("https://t.me/s/TikvahEthiopia") == "TikvahEthiopia"
    with pytest.raises(ValueError):
        sanitize_telegram_handle("../../etc/passwd")


def test_bulletin_jinja2_autoescapes_xss(isolated_env):
    payload = '"><script>alert("xss")</script>'
    html_out = render_sdat_bulletin_html(
        edition=payload,
        chief_note="<img src=x onerror=alert(1)>",
        articles_override=[],
    )
    assert "<script>alert" not in html_out
    assert "<img src=x onerror=" not in html_out
    assert "&lt;script&gt;" in html_out


def test_security_headers_and_cors_put(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.headers.get("x-content-type-options") == "nosniff"
    assert resp.headers.get("x-frame-options") == "SAMEORIGIN"
    assert resp.headers.get("referrer-policy") == "no-referrer"
    assert "content-security-policy" in resp.headers

    # Vérifier que CORS autorise PUT sur une IP Tailscale CGNAT valide
    preflight = client.options(
        "/api/sources/1",
        headers={
            "Origin": "http://100.100.10.20:8080",
            "Access-Control-Request-Method": "PUT",
        },
    )
    assert preflight.status_code == 200
    assert "PUT" in preflight.headers.get("access-control-allow-methods", "")

    # Et rejette une IP publique hors 100.64.0.0/10 (ex: 100.1.2.3)
    bad_preflight = client.options(
        "/api/sources/1",
        headers={
            "Origin": "http://100.1.2.3:8080",
            "Access-Control-Request-Method": "PUT",
        },
    )
    assert "access-control-allow-origin" not in bad_preflight.headers


def test_spa_fallback_blocks_path_traversal(client):
    resp = client.get("/..%2F..%2Fapp%2Fdatabase.py")
    # Doit soit renvoyer 404, soit le HTML de la SPA, jamais du code source Python
    assert "def get_db_connection" not in resp.text
    assert "CREATE TABLE" not in resp.text


def test_safe_fetch_decodes_windows_1256_arabic_from_header_and_meta():
    from app.core.security import SafeFetchResult, decode_http_bytes

    arabic_html = '<html><head><meta http-equiv="Content-Type" content="text/html; charset=windows-1256"><title>مأرب برس - أخبار اليمن</title></head><body>خبر عاجل في مأرب</body></html>'
    raw = arabic_html.encode("windows-1256")

    # 1. Via en-tête Content-Type
    res_hdr = SafeFetchResult(
        url="https://marebpress.net/",
        status_code=200,
        headers={"content-type": "text/html; charset=windows-1256"},
        content=raw,
        content_type="text/html; charset=windows-1256",
    )
    assert "مأرب برس" in res_hdr.text
    assert "\ufffd" not in res_hdr.text

    # 2. Via balise HTML <meta> sans en-tête charset HTTP
    decoded_meta = decode_http_bytes(raw, content_type="text/html")
    assert "خبر عاجل في مأرب" in decoded_meta
    assert "\ufffd" not in decoded_meta


