from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver

from apps.ai_engine.models import AIGenerationJob
from apps.ai_engine.services.subjects import user_subject

from .models import Roadmap

# Session key that remembers which guest subject produced results in this browser session.
GUEST_SUBJECT_SESSION_KEY = "ai_guest_subject_key"


@receiver(user_logged_in)
def claim_guest_results(sender, request, user, **kwargs):
    """After login, results generated as a guest belong to the user. No new AI request is made."""
    if request is None:
        return
    guest_key = request.session.pop(GUEST_SUBJECT_SESSION_KEY, None)
    if not guest_key or not guest_key.startswith("guest:"):
        return
    new_key = user_subject(user).key
    AIGenerationJob.objects.filter(subject_key=guest_key, owner__isnull=True).update(
        subject_key=new_key,
        owner=user,
        expires_at=None,
    )
    Roadmap.objects.filter(subject_key=guest_key, owner__isnull=True).update(
        subject_key=new_key,
        owner=user,
        expires_at=None,
    )
