from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone


def user_display_name(user):
    return user.get_full_name().strip() or user.username


def notify_admin(subject, message, initiator):
    plain_message = f"Initiated by: {initiator}\n\n{message}"
    html_message = render_to_string(
        "emails/admin_notification.html",
        {
            "subject": subject,
            "message": message,
            "initiator": initiator,
            "current_year": timezone.now().year,
        },
    )
    transaction.on_commit(
        lambda: send_mail(
            subject,
            plain_message,
            settings.DEFAULT_FROM_EMAIL,
            [settings.ADMIN_NOTIFICATION_EMAIL],
            html_message=html_message,
            fail_silently=False,
        ),
        robust=True,
    )
