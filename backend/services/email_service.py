"""
Real Email Delivery Service for SAMADHANX Gmail OTP & Verification Links.

Supports:
  1. SMTP (recommended for Gmail App Password, Brevo, SendGrid SMTP, Mailgun, etc.)
     Env vars: SMTP_HOST, SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD, SMTP_USE_TLS,
               SMTP_FROM_EMAIL, SMTP_FROM_NAME
  2. Resend HTTP API (great fallback when hosting blocks outbound SMTP ports)
     Env vars: RESEND_API_KEY, SMTP_FROM_EMAIL

Integrity safeguard:
  - Never pretends an email was sent when no real delivery provider is configured.
  - Never exposes SMTP passwords or API keys in logs, frontend code, or API responses.
"""
import html
import json
import logging
import smtplib
import ssl
import urllib.error
import urllib.request
from email.message import EmailMessage
from typing import Tuple

from backend.config import settings

logger = logging.getLogger("samadhanx.email")


def get_email_provider_status() -> dict:
    """Return honest provider configuration status (never leaks credentials)."""
    if settings.RESEND_API_KEY and (settings.SMTP_FROM_EMAIL or settings.SMTP_USERNAME):
        return {"configured": True, "provider": "resend"}
    if settings.SMTP_HOST and settings.SMTP_USERNAME and settings.SMTP_PASSWORD:
        return {"configured": True, "provider": "smtp"}
    logger.warning(
        "Email verification provider not configured. Set SMTP_HOST/SMTP_PORT/SMTP_USERNAME/SMTP_PASSWORD "
        "or RESEND_API_KEY in server environment variables."
    )
    return {
        "configured": False,
        "provider": "none",
        "message": "Email verification is temporarily unavailable. Please try again later or contact support.",
    }


def _send_via_resend(to_email: str, subject: str, text_body: str, html_body: str) -> Tuple[bool, str]:
    from_addr = settings.SMTP_FROM_EMAIL or settings.SMTP_USERNAME
    payload = json.dumps({
        "from": f"{settings.SMTP_FROM_NAME} <{from_addr}>",
        "to": [to_email],
        "subject": subject,
        "text": text_body,
        "html": html_body,
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=payload,
        headers={
            "Authorization": f"Bearer {settings.RESEND_API_KEY}",
            "Content-Type": "application/json",
            "User-Agent": "SAMADHANX/2.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            if 200 <= resp.status < 300:
                return True, "resend"
            return False, f"Email provider returned HTTP {resp.status}."
    except urllib.error.HTTPError as exc:
        logger.warning("Resend API delivery failed: HTTP %s", exc.code)
        return False, "Could not deliver the verification email right now. Please try again later."
    except Exception as exc:
        logger.warning("Resend API error: %s", type(exc).__name__)
        return False, "Could not reach the email delivery service. Please try again later."


def _send_via_smtp(to_email: str, subject: str, text_body: str, html_body: str) -> Tuple[bool, str]:
    from_addr = settings.SMTP_FROM_EMAIL or settings.SMTP_USERNAME
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"{settings.SMTP_FROM_NAME} <{from_addr}>"
    msg["To"] = to_email
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    host = settings.SMTP_HOST
    port = int(settings.SMTP_PORT)
    ctx = ssl.create_default_context()
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=12, context=ctx) as server:
                server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=12) as server:
                if settings.SMTP_USE_TLS:
                    server.starttls(context=ctx)
                server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
                server.send_message(msg)
        return True, "smtp"
    except smtplib.SMTPAuthenticationError:
        logger.error("SMTP authentication failed — verify SMTP_USERNAME/SMTP_PASSWORD (use a Gmail App Password).")
        return False, "Email server authentication failed. Please contact the portal administrator."
    except smtplib.SMTPRecipientsRefused:
        return False, "The Gmail server rejected this recipient address. Please double-check your Gmail."
    except Exception as exc:
        logger.warning("SMTP delivery error: %s", type(exc).__name__)
        return False, "Could not send verification email right now. Please try again shortly."


def send_verification_email(to_email: str, otp_code: str, verify_link: str, purpose: str = "registration") -> Tuple[bool, str]:
    """Send a real Gmail OTP & clickable verification link."""
    status = get_email_provider_status()
    if not status["configured"]:
        return False, "not_configured"

    is_reset = purpose == "password_reset"
    is_login = purpose == "login"
    subject = (
        "SAMADHANX — Password Reset Verification Code"
        if is_reset
        else "SAMADHANX — Your Login OTP Code"
        if is_login
        else "SAMADHANX — Verify Your Email Address"
    )
    heading = (
        "Reset Your Password"
        if is_reset
        else "Sign In with OTP"
        if is_login
        else "Verify Your Email Address"
    )
    intro = (
        "Use this 6-digit verification code to reset your SAMADHANX password."
        if is_reset
        else "Use this 6-digit one-time code to sign in to your SAMADHANX account."
        if is_login
        else "Use this 6-digit verification code to verify your email address."
    )
    mins = settings.OTP_EXPIRE_MINUTES
    text_body = (
        f"SAMADHANX — {heading}\n\n"
        f"{intro}\n\n"
        f"Verification Code: {otp_code}\n\n"
        + ("" if (is_reset or is_login or not verify_link) else f"Or click this link to verify: {verify_link}\n\n")
        + f"This code expires in {mins} minutes. If you did not request this, you can safely ignore this email."
    )
    link_block = "" if (is_reset or is_login or not verify_link) else (
        f'<p style="margin:20px 0;"><a href="{html.escape(verify_link, quote=True)}" '
        'style="background:#0b2545;color:#ffffff;padding:10px 20px;border-radius:6px;text-decoration:none;font-weight:600;">'
        'Verify Email Address</a></p>'
    )
    html_body = f"""
    <div style="font-family:Arial,sans-serif;max-width:520px;margin:0 auto;padding:24px;border:1px solid #e2e8f0;border-radius:8px;color:#0f172a;">
      <h2 style="margin:0 0 8px 0;color:#0b2545;">SAMADHANX</h2>
      <h3 style="margin:0 0 12px 0;font-size:18px;">{html.escape(heading)}</h3>
      <p style="font-size:14px;line-height:1.5;color:#334155;">{html.escape(intro)}</p>
      <div style="background:#f1f5f9;border:1px solid #cbd5e1;border-radius:6px;padding:14px;text-align:center;margin:18px 0;">
        <span style="font-size:28px;font-weight:700;letter-spacing:6px;color:#0b2545;">{html.escape(otp_code)}</span>
      </div>
      {link_block}
      <p style="font-size:12px;color:#64748b;margin-top:16px;">
        This code expires in {mins} minutes. If you did not request this email, please ignore it.
      </p>
    </div>
    """

    if status["provider"] == "resend":
        return _send_via_resend(to_email, subject, text_body, html_body)
    return _send_via_smtp(to_email, subject, text_body, html_body)
