"""Alert emails to the owner (ALERT_EMAIL_TO). Sending needs no database, so it works during an outage."""
import logging
from email.utils import formataddr

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.utils.html import escape

log = logging.getLogger(__name__)


def sender():
    address = getattr(settings, "EMAIL_HOST_USER", "") or settings.DEFAULT_FROM_EMAIL
    return formataddr((f"{settings.REPORT_FROM_NAME} Monitoring", address))


def send_alert(subject, lines):
    """One short email to the owner. Returns False (and logs) when there is no one to send to or sending fails."""
    recipients = settings.ALERT_EMAIL_TO
    if not recipients:
        log.warning("ALERT_EMAIL_TO is empty: alert not sent: %s", subject)
        return False
    footer = f"Sent by the hourly job \"Keep the database up\". Site: {settings.SITE_URL}"
    text = "\n".join(lines) + "\n\n" + footer
    items = "".join(f'<p style="margin:0 0 10px">{escape(line)}</p>' for line in lines)
    html = (
        '<div style="font:15px/1.5 -apple-system,Segoe UI,Arial,sans-serif;color:#191919;max-width:560px">'
        f'<div style="background:#8B1E1E;color:#fff;padding:14px 18px;font-weight:600">{escape(subject)}</div>'
        f'<div style="padding:16px 18px;border:1px solid #e5e5e5;border-top:0">{items}'
        f'<p style="margin:16px 0 0;color:#666;font-size:12px">{escape(footer)}</p></div></div>')
    message = EmailMultiAlternatives(f"[{settings.APP_NAME}] {subject}", text, sender(), recipients)
    message.attach_alternative(html, "text/html")
    try:
        message.send()
    except Exception:  # SMTP or network trouble must not stop the keep-up job
        log.exception("Alert not sent: %s", subject)
        return False
    return True
