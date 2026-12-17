"""
Service unifié d'Alertes Temps Réel & Diffusion Proactive (OpenVeille V6).
Supporte 3 types de canaux configurables en base (`notification_channels`) ou via `.env` :
1. Telegram Bot API (`https://api.telegram.org/bot<TOKEN>/sendMessage`)
2. Email SMTP (STARTTLS/SSL, HTML + pièce jointe Word .docx pour les bulletins planifiés)
3. Webhook HTTP générique (protégé par `safe_fetch()` anti-SSRF)

Inclut un anti-spam par cooldown (`notification_log`) et s'exécute toujours hors transaction SQLite.
"""

import asyncio
import html
import json
import logging
import os
import smtplib
from email.message import EmailMessage
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.core.config import get_settings
from app.core.security import SSRFError, safe_fetch, sanitize_safe_href
from app.database import get_db_connection, utc_now_iso, utc_offset_iso

logger = logging.getLogger("openveille.notifier")


def list_notification_channels() -> List[Dict[str, Any]]:
    """Liste tous les canaux de notification configurés (masque les secrets sensibles)."""
    with get_db_connection() as conn:
        rows = conn.execute("""
            SELECT id, name, channel_type, config_json, is_active,
                   trigger_priority, trigger_digest, last_sent_at, last_error, created_at
            FROM notification_channels
            ORDER BY id ASC
        """).fetchall()
    result = []
    for r in rows:
        item = dict(r)
        try:
            cfg = json.loads(item.get("config_json") or "{}")
        except Exception:
            cfg = {}
        # Masquer tokens/mots de passe dans l'affichage public
        safe_cfg = dict(cfg)
        for secret_key in ("bot_token", "smtp_password", "secret", "auth_header"):
            if safe_cfg.get(secret_key):
                val = str(safe_cfg[secret_key])
                safe_cfg[secret_key] = f"{val[:4]}••••{val[-2:]}" if len(val) > 8 else "••••••"
        item["config"] = safe_cfg
        result.append(item)
    return result


def get_notification_logs(limit: int = 40) -> List[Dict[str, Any]]:
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT nl.id, nl.channel_id, nc.name AS channel_name, nc.channel_type,
                   nl.article_id, nl.cluster_key, nl.event_type, nl.status, nl.error_msg, nl.sent_at
            FROM notification_log nl
            LEFT JOIN notification_channels nc ON nl.channel_id = nc.id
            ORDER BY nl.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def _was_recently_notified(channel_id: int, article_id: Optional[int], cluster_key: Optional[str], cooldown_min: int = 30) -> bool:
    cutoff = utc_offset_iso(minutes=cooldown_min)
    with get_db_connection() as conn:
        if article_id:
            row = conn.execute(
                "SELECT 1 FROM notification_log WHERE channel_id = ? AND article_id = ? AND status = 'sent' LIMIT 1",
                (channel_id, article_id),
            ).fetchone()
            if row:
                return True
        if cluster_key:
            row = conn.execute(
                """
                SELECT 1 FROM notification_log
                WHERE channel_id = ? AND cluster_key = ? AND status = 'sent' AND sent_at >= ?
                LIMIT 1
                """,
                (channel_id, cluster_key, cutoff),
            ).fetchone()
            if row:
                return True
    return False


def _record_notification_log(
    channel_id: Optional[int],
    event_type: str,
    status: str,
    article_id: Optional[int] = None,
    cluster_key: Optional[str] = None,
    error_msg: Optional[str] = None,
) -> None:
    now_iso = utc_now_iso()
    with get_db_connection() as conn:
        conn.execute(
            """
            INSERT INTO notification_log (channel_id, article_id, cluster_key, event_type, status, error_msg, sent_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (channel_id, article_id, cluster_key, event_type, status, (error_msg or "")[:500] or None, now_iso),
        )
        if channel_id:
            if status == "sent":
                conn.execute(
                    "UPDATE notification_channels SET last_sent_at = ?, last_error = NULL WHERE id = ?",
                    (now_iso, channel_id),
                )
            else:
                conn.execute(
                    "UPDATE notification_channels SET last_error = ? WHERE id = ?",
                    ((error_msg or "Erreur inconnue")[:300], channel_id),
                )
        conn.commit()


async def send_telegram_message(bot_token: str, chat_id: str, html_text: str) -> Tuple[bool, str]:
    """Envoie un message HTML sécurisé via l'API Telegram Bot officielle."""
    if not bot_token or not chat_id:
        return False, "bot_token ou chat_id manquant."
    api_url = f"https://api.telegram.org/bot{bot_token.strip()}/sendMessage"
    payload = {
        "chat_id": str(chat_id).strip(),
        "text": html_text[:4000],
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    try:
        async with httpx.AsyncClient(timeout=12.0, verify=True) as client:
            resp = await client.post(api_url, json=payload)
            if resp.status_code == 200:
                return True, "Message Telegram envoyé."
            return False, f"Telegram HTTP {resp.status_code}: {resp.text[:200]}"
    except Exception as exc:
        return False, f"Erreur Telegram : {exc}"


async def send_telegram_photo(
    bot_token: str,
    chat_id: str,
    photo_bytes: bytes,
    caption_html: str = "",
    filename: str = "carte_tactique_sdat.png",
) -> Tuple[bool, str]:
    """Envoie une image PNG (carte tactique SITREP) via Telegram Bot API sendPhoto."""
    if not bot_token or not chat_id:
        return False, "Configuration Telegram incomplète (bot_token ou chat_id manquant)."
    api_url = f"https://api.telegram.org/bot{bot_token}/sendPhoto"
    data = {
        "chat_id": str(chat_id),
        "caption": (caption_html or "")[:1024],
        "parse_mode": "HTML",
    }
    files = {"photo": (filename, photo_bytes, "image/png")}
    try:
        async with httpx.AsyncClient(timeout=20.0, verify=True) as client:
            resp = await client.post(api_url, data=data, files=files)
            if resp.status_code == 200:
                return True, "Carte PNG Telegram envoyée."
            return False, f"Telegram sendPhoto HTTP {resp.status_code}: {resp.text[:200]}"
    except Exception as exc:
        return False, f"Erreur Telegram sendPhoto : {exc}"


def _send_smtp_sync(
    *,
    smtp_host: str,
    smtp_port: int,
    smtp_user: str,
    smtp_password: str,
    smtp_from: str,
    recipients: List[str],
    subject: str,
    html_body: str,
    text_body: str,
    use_tls: bool = True,
    attachment_bytes: Optional[bytes] = None,
    attachment_filename: Optional[str] = None,
    image_bytes: Optional[bytes] = None,
    image_filename: Optional[str] = None,
) -> Tuple[bool, str]:
    if not smtp_host or not recipients:
        return False, "Configuration SMTP incomplète (hôte ou destinataires manquants)."

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = smtp_from or smtp_user or "openveille@sdat.local"
    msg["To"] = ", ".join(recipients)
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    if attachment_bytes and attachment_filename:
        msg.add_attachment(
            attachment_bytes,
            maintype="application",
            subtype="vnd.openxmlformats-officedocument.wordprocessingml.document",
            filename=attachment_filename,
        )
    if image_bytes and image_filename:
        msg.add_attachment(
            image_bytes,
            maintype="image",
            subtype="png",
            filename=image_filename,
        )

    try:
        if smtp_port == 465:
            with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=15) as server:
                if smtp_user and smtp_password:
                    server.login(smtp_user, smtp_password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
                server.ehlo()
                if use_tls:
                    server.starttls()
                    server.ehlo()
                if smtp_user and smtp_password:
                    server.login(smtp_user, smtp_password)
                server.send_message(msg)
        return True, f"Email envoyé à {len(recipients)} destinataire(s)."
    except Exception as exc:
        return False, f"Erreur SMTP : {exc}"


async def send_email_notification(
    cfg: Dict[str, Any],
    subject: str,
    html_body: str,
    text_body: str,
    attachment_bytes: Optional[bytes] = None,
    attachment_filename: Optional[str] = None,
    image_bytes: Optional[bytes] = None,
    image_filename: Optional[str] = None,
) -> Tuple[bool, str]:
    settings = get_settings()
    host = cfg.get("smtp_host") or settings.smtp_host
    port = int(cfg.get("smtp_port") or settings.smtp_port or 587)
    user = cfg.get("smtp_user") or settings.smtp_user
    password = cfg.get("smtp_password") or settings.smtp_password
    sender = cfg.get("smtp_from") or settings.smtp_from or user
    raw_rec = cfg.get("recipients") or settings.smtp_recipients or ""
    if isinstance(raw_rec, list):
        recipients = [str(r).strip() for r in raw_rec if str(r).strip()]
    else:
        recipients = [r.strip() for r in str(raw_rec).split(",") if r.strip()]
    use_tls = bool(cfg.get("smtp_use_tls", settings.smtp_use_tls))

    return await asyncio.to_thread(
        _send_smtp_sync,
        smtp_host=host,
        smtp_port=port,
        smtp_user=user,
        smtp_password=password,
        smtp_from=sender,
        recipients=recipients,
        subject=subject,
        html_body=html_body,
        text_body=text_body,
        use_tls=use_tls,
        attachment_bytes=attachment_bytes,
        attachment_filename=attachment_filename,
        image_bytes=image_bytes,
        image_filename=image_filename,
    )


async def send_webhook_notification(webhook_url: str, payload: Dict[str, Any], auth_header: str = "") -> Tuple[bool, str]:
    """Envoie un webhook JSON via `safe_fetch()` (protégé Anti-SSRF & redirections)."""
    headers = {"Content-Type": "application/json"}
    if auth_header:
        headers["Authorization"] = auth_header
    try:
        res = await safe_fetch(
            webhook_url,
            method="POST",
            headers=headers,
            json_body=payload,
            timeout=8.0,
            max_bytes=256 * 1024,
        )
        if 200 <= res.status_code < 300:
            return True, f"Webhook HTTP {res.status_code}"
        return False, f"Webhook HTTP {res.status_code}: {res.text[:160]}"
    except SSRFError as exc:
        return False, f"[SEC-SSRF] Webhook bloqué : {exc}"
    except Exception as exc:
        return False, f"Erreur webhook : {exc}"


async def dispatch_channel(
    channel: Dict[str, Any],
    *,
    subject: str,
    text_body: str,
    html_body: str,
    webhook_payload: Dict[str, Any],
    telegram_html: Optional[str] = None,
    attachment_bytes: Optional[bytes] = None,
    attachment_filename: Optional[str] = None,
    image_bytes: Optional[bytes] = None,
    image_filename: Optional[str] = None,
    image_caption_html: Optional[str] = None,
) -> Tuple[bool, str]:
    ctype = (channel.get("channel_type") or "").lower()
    try:
        cfg = json.loads(channel.get("config_json") or "{}")
    except Exception:
        cfg = {}

    if ctype == "telegram":
        settings = get_settings()
        token = cfg.get("bot_token") or settings.telegram_bot_token
        chat_id = cfg.get("chat_id") or settings.telegram_chat_id
        if image_bytes:
            ok_img, info_img = await send_telegram_photo(
                token,
                chat_id,
                image_bytes,
                caption_html=image_caption_html or f"🗺️ <b>{html.escape(subject)}</b>",
                filename=image_filename or "carte_tactique_sdat.png",
            )
            if not ok_img:
                return False, info_img
        return await send_telegram_message(token, chat_id, telegram_html if telegram_html is not None else html_body)
    elif ctype == "email":
        return await send_email_notification(
            cfg,
            subject=subject,
            html_body=html_body,
            text_body=text_body,
            attachment_bytes=attachment_bytes,
            attachment_filename=attachment_filename,
            image_bytes=image_bytes,
            image_filename=image_filename,
        )
    elif ctype == "webhook":
        url = cfg.get("url") or cfg.get("webhook_url") or ""
        return await send_webhook_notification(url, webhook_payload, cfg.get("auth_header", ""))
    return False, f"Type de canal inconnu : {ctype}"


async def notify_priority_article(
    *,
    article_id: int,
    title: str,
    source_name: str,
    url: str,
    rule_name: str = "",
    matched_term: str = "",
    cluster_key: Optional[str] = None,
    extra_webhook_url: Optional[str] = None,
) -> int:
    """
    Diffuse une alerte prioritaire sur tous les canaux actifs (`trigger_priority = 1`)
    + éventuel webhook direct défini dans une règle SDAT (toujours hors transaction SQLite).
    """
    settings = get_settings()
    safe_link = sanitize_safe_href(url)
    desk_link = f"{settings.app_base_url.rstrip('/')}/?article={article_id}"
    sent_count = 0

    subject = f"🚨 [ALERTE SDAT] {title[:110]}"
    html_msg = (
        f"🚨 <b>ALERTE PRIORITAIRE OPENVEILLE SDAT</b>\n\n"
        f"<b>{html.escape(title)}</b>\n"
        f"📰 Source : <i>{html.escape(source_name)}</i>\n"
        + (f"🎯 Règle : {html.escape(rule_name)}" + (f" ({html.escape(matched_term)})" if matched_term else "") + "\n" if rule_name else "")
        + f"🔗 <a href=\"{html.escape(safe_link)}\">Source originale</a> | "
        f"<a href=\"{html.escape(desk_link)}\">Ouvrir sur OpenVeille</a>"
    )
    text_msg = f"ALERTE PRIORITAIRE SDAT\n{title}\nSource: {source_name}\nRègle: {rule_name}\nURL: {safe_link}\nDesk: {desk_link}"
    wh_payload = {
        "event": "OPENVEILLE_PRIORITY_ALERT",
        "article_id": article_id,
        "title": title,
        "source": source_name,
        "url": safe_link,
        "desk_url": desk_link,
        "rule": rule_name,
        "matched_term": matched_term,
        "cluster_key": cluster_key,
        "timestamp": utc_now_iso(),
    }

    if extra_webhook_url:
        ok, err = await send_webhook_notification(extra_webhook_url, wh_payload)
        _record_notification_log(None, "priority_alert", "sent" if ok else "failed", article_id, cluster_key, None if ok else err)
        if ok:
            sent_count += 1

    with get_db_connection() as conn:
        channels = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM notification_channels WHERE is_active = 1 AND trigger_priority = 1"
            ).fetchall()
        ]

    for ch in channels:
        if _was_recently_notified(ch["id"], article_id, cluster_key, cooldown_min=30):
            continue
        ok, info = await dispatch_channel(
            ch,
            subject=subject,
            text_body=text_msg,
            html_body=html_msg,
            webhook_payload=wh_payload,
        )
        _record_notification_log(
            ch["id"],
            "priority_alert",
            "sent" if ok else "failed",
            article_id=article_id,
            cluster_key=cluster_key,
            error_msg=None if ok else info,
        )
        if ok:
            sent_count += 1

    return sent_count


async def broadcast_bulletin_digest(
    edition: str = "Matinée",
    period_filter: str = "24h",
    include_docx: bool = True,
) -> Dict[str, Any]:
    """
    Diffuse le bulletin / digest matinal sur tous les canaux actifs abonnés (`trigger_digest = 1`).
    Joint automatiquement le document Word (.docx) pour les canaux Email SMTP.
    """
    from app.bulletin_engine import (
        generate_bulletin_messaging_summary,
        generate_sdat_bulletin_docx,
        get_starred_articles_for_bulletin,
    )
    from app.database import get_bulletin_draft

    draft = get_bulletin_draft()
    chief_note = draft.get("chief_note", "")
    articles = await asyncio.to_thread(get_starred_articles_for_bulletin, period_filter, True)

    summary_text = await asyncio.to_thread(
        generate_bulletin_messaging_summary,
        edition=edition,
        period_filter=period_filter,
        chief_note=chief_note,
    )

    docx_bytes = None
    docx_name = None
    if include_docx and articles:
        docx_bytes = await asyncio.to_thread(
            generate_sdat_bulletin_docx,
            edition=edition,
            period_filter=period_filter,
            density_mode=draft.get("density_mode", "complet"),
            chief_note=chief_note,
        )
        import unicodedata
        ascii_ed = unicodedata.normalize("NFKD", edition).encode("ascii", "ignore").decode("ascii")
        safe_ed = "".join(c for c in ascii_ed if c.isalnum() or c in ("-", "_")) or "Edition"
        docx_name = f"Revue_Presse_SDAT_{safe_ed}.docx"

    email_html = (
        f"<h3>📰 REVUE DE PRESSE SDAT — Édition {html.escape(edition)}</h3>"
        f"<pre style='font-family:system-ui,sans-serif;white-space:pre-wrap;'>{html.escape(summary_text)}</pre>"
    )
    # Telegram Bot API HTML n'accepte pas <h3> ni style=... (uniquement <b>, <i>, <pre>, <a>)
    tg_summary = summary_text[:3750] + ("\n[...]" if len(summary_text) > 3750 else "")
    telegram_html = (
        f"📰 <b>REVUE DE PRESSE SDAT — Édition {html.escape(edition)}</b>\n\n"
        f"<pre>{html.escape(tg_summary)}</pre>"
    )
    subject = f"📰 Revue de Presse SDAT — Édition {edition} ({len(articles)} dépêche(s))"
    wh_payload = {
        "event": "OPENVEILLE_DIGEST",
        "edition": edition,
        "articles_count": len(articles),
        "summary": summary_text,
        "timestamp": utc_now_iso(),
    }

    with get_db_connection() as conn:
        channels = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM notification_channels WHERE is_active = 1 AND trigger_digest = 1"
            ).fetchall()
        ]

    sent = 0
    errors = []
    for ch in channels:
        ok, info = await dispatch_channel(
            ch,
            subject=subject,
            text_body=summary_text,
            html_body=email_html,
            telegram_html=telegram_html,
            webhook_payload=wh_payload,
            attachment_bytes=docx_bytes,
            attachment_filename=docx_name,
        )
        _record_notification_log(ch["id"], "digest", "sent" if ok else "failed", error_msg=None if ok else info)
        if ok:
            sent += 1
        else:
            errors.append(f"{ch['name']}: {info}")

    return {"channels_targeted": len(channels), "sent": sent, "errors": errors, "articles_count": len(articles)}
