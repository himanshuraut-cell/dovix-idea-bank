"""Who an AI request belongs to: a registered user, or a guest identified by a keyed hash of their session."""
import hashlib
import hmac
from dataclasses import dataclass

from django.conf import settings


@dataclass(frozen=True)
class Subject:
    key: str
    user: object = None

    @property
    def is_guest(self):
        return self.user is None


def user_subject(user):
    return Subject(key=f"user:{user.pk}", user=user)


def guest_subject(session_key):
    # Keyed hash so the stored value cannot be reversed to a session key.
    digest = hmac.new(settings.SECRET_KEY.encode(), session_key.encode(), hashlib.sha256).hexdigest()
    return Subject(key=f"guest:{digest}")


def subject_from_key(key):
    """Rebuild the subject from its stored key. Used by background tasks, which have no request."""
    if key.startswith("user:"):
        from django.contrib.auth import get_user_model

        user = get_user_model().objects.get(pk=int(key.split(":", 1)[1]))
        return user_subject(user)
    return Subject(key=key)


def subject_for_request(request):
    if request.user.is_authenticated:
        return user_subject(request.user)
    if not request.session.session_key:
        request.session.save()
    return guest_subject(request.session.session_key)
