import logging, smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from app.core.config import settings

log = logging.getLogger("onnerp.email")

def send_html_email(to_email: str, subject: str, html_body: str, fallback_text: str = "") -> bool:
    if not settings.smtp_host or not settings.smtp_user:
        log.warning("SMTP not configured. Email to %s | %s\n%s", to_email, subject, fallback_text or html_body)
        return False
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = settings.smtp_from or settings.smtp_user
    msg["To"] = to_email
    if fallback_text:
        msg.attach(MIMEText(fallback_text, "plain"))
    msg.attach(MIMEText(html_body, "html"))
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as s:
            s.ehlo()
            if s.has_extn("starttls"):
                s.starttls()
                s.ehlo()
            if s.has_extn("auth") and settings.smtp_pass:
                s.login(settings.smtp_user, settings.smtp_pass)
            s.sendmail(msg["From"], [to_email], msg.as_string())
        return True
    except Exception as e:
        log.error("SMTP send failed: %s", e)
        return False
