import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import urlencode

from app.core.config import settings


class InvitationDeliveryError(Exception):
    pass


def send_workspace_invitation(
    recipient: str,
    workspace_name: str,
    inviter_name: str,
    token: str,
    expires_in_days: int,
) -> None:
    invitation_url = (
        f"{settings.public_app_url.rstrip('/')}/invitations/accept"
        f"#{urlencode({'token': token})}"
    )
    message = EmailMessage()
    message["Subject"] = "You are invited to a FlowForge workspace"
    message["From"] = settings.smtp_sender
    message["To"] = recipient
    message.set_content(
        f"{inviter_name} invited you to join the {workspace_name} workspace.\n\n"
        f"Sign in to the account for this email address and accept the invitation:\n"
        f"{invitation_url}\n\n"
        f"This single-use invitation expires in {expires_in_days} days."
    )

    try:
        if settings.smtp_security == "ssl":
            with smtplib.SMTP_SSL(
                settings.smtp_host,
                settings.smtp_port,
                timeout=settings.smtp_timeout_seconds,
                context=ssl.create_default_context(),
            ) as smtp:
                _send_message(smtp, message)
            return

        with smtplib.SMTP(
            settings.smtp_host,
            settings.smtp_port,
            timeout=settings.smtp_timeout_seconds,
        ) as smtp:
            if settings.smtp_security == "starttls":
                smtp.starttls(context=ssl.create_default_context())
                smtp.ehlo()
            _send_message(smtp, message)
    except (OSError, smtplib.SMTPException) as exc:
        raise InvitationDeliveryError from exc


def _send_message(smtp: smtplib.SMTP, message: EmailMessage) -> None:
    if settings.smtp_username and settings.smtp_password:
        smtp.login(settings.smtp_username, settings.smtp_password)
    smtp.send_message(message)
