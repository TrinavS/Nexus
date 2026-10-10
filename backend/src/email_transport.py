"""Outbound email delivery for inbox replies using a configured SMTP server."""
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import parseaddr


_ADDRESS = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class SMTPConfigurationError(Exception):
    """SMTP is not configured well enough to send safely."""


class SMTPDeliveryError(Exception):
    """The SMTP server did not confirm delivery of the message."""


def status(config):
    host = str(config.get("SMTP_HOST", "") or "").strip()
    sender = str(config.get("SMTP_FROM", "") or "").strip()
    username = str(config.get("SMTP_USERNAME", "") or "")
    password = str(config.get("SMTP_PASSWORD", "") or "")
    use_tls = bool(config.get("SMTP_USE_TLS", True))
    use_ssl = bool(config.get("SMTP_USE_SSL", False))
    port = config.get("SMTP_PORT", 587)
    try:
        port = int(port)
    except (TypeError, ValueError):
        port = 0

    sender_address = parseaddr(sender)[1]
    missing = []
    if not host:
        missing.append("SMTP_HOST")
    if not sender or any(ch in sender for ch in "\r\n") or not _ADDRESS.fullmatch(sender_address):
        missing.append("SMTP_FROM")
    if not 1 <= port <= 65535:
        missing.append("a valid SMTP_PORT")
    if bool(username) != bool(password):
        missing.append("both SMTP_USERNAME and SMTP_PASSWORD (or neither)")
    if use_tls and use_ssl:
        missing.append("only one of SMTP_USE_TLS and SMTP_USE_SSL")
    if not use_tls and not use_ssl:
        missing.append("SMTP transport encryption (STARTTLS or SSL/TLS)")

    ready = not missing
    security = "SSL/TLS" if use_ssl else "STARTTLS" if use_tls else "unencrypted"
    return {
        "configured": ready,
        "host": host,
        "port": port,
        "from": sender if sender_address and _ADDRESS.fullmatch(sender_address) else "",
        "security": security,
        "message": "SMTP is ready for inbox email replies." if ready else
                   "SMTP is not ready. Configure " + ", ".join(missing) + " in the backend environment, then restart the backend.",
    }


def send(config, recipient, subject, body):
    """Deliver one plain-text message. Never expose server responses or credentials to callers."""
    state = status(config)
    if not state["configured"]:
        raise SMTPConfigurationError(state["message"])

    recipient = str(recipient or "").strip()
    if not _ADDRESS.fullmatch(recipient):
        raise SMTPDeliveryError("The customer email address is invalid, so the message was not sent.")
    subject = str(subject or "Your message").replace("\r", " ").replace("\n", " ").strip()[:200]

    try:
        message = EmailMessage()
        message["From"] = state["from"]
        message["To"] = recipient
        message["Subject"] = subject
        message.set_content(str(body))
    except (TypeError, ValueError):
        raise SMTPDeliveryError("The email headers are invalid, so the message was not sent.") from None

    host, port = state["host"], state["port"]
    timeout = max(1, int(config.get("SMTP_TIMEOUT", 20)))
    username = str(config.get("SMTP_USERNAME", "") or "")
    password = str(config.get("SMTP_PASSWORD", "") or "")
    try:
        if config.get("SMTP_USE_SSL", False):
            with smtplib.SMTP_SSL(host, port, timeout=timeout, context=ssl.create_default_context()) as server:
                if username:
                    server.login(username, password)
                refused = server.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=timeout) as server:
                server.ehlo()
                if config.get("SMTP_USE_TLS", True):
                    server.starttls(context=ssl.create_default_context())
                    server.ehlo()
                if username:
                    server.login(username, password)
                refused = server.send_message(message)
        if refused:
            raise SMTPDeliveryError("The SMTP server refused the recipient, so the message was not sent.")
    except SMTPDeliveryError:
        raise
    except (OSError, smtplib.SMTPException, ssl.SSLError, ValueError):
        raise SMTPDeliveryError("SMTP delivery failed. Check the server settings and credentials, then retry.") from None

