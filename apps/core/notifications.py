"""Create in-app notifications, and optionally email them. Repeats of the same event are ignored."""
import logging

from django.core.mail import send_mail
from django.db import IntegrityError, transaction

from .models import Notification

logger = logging.getLogger(__name__)


def notify(user, kind, title, body="", link="", dedupe_key="", email=False):
    if user is None:
        return None
    try:
        with transaction.atomic():
            note = Notification.objects.create(user=user, kind=kind, title=title[:200], body=body[:500],
                                               link=link[:300], dedupe_key=dedupe_key[:120])
    except IntegrityError:
        return None  # already notified about this event
    if email and user.email:
        try:
            send_mail(subject=f"Dovix Idea Bank: {title}"[:200], message=f"{body}\n\n{link}".strip(),
                      from_email=None, recipient_list=[user.email], fail_silently=True)
        except Exception:  # noqa: BLE001 - email must never break the action that caused it
            logger.exception("Notification email failed for user %s", user.pk)
    return note
