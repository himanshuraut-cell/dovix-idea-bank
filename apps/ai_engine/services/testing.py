"""Connection and model tests used by the admin 'Test' actions. Results are returned, not hidden."""
from django.utils import timezone

from ..providers.adapters import get_adapter
from ..providers.base import AIProviderError, AIRequest

CONNECTION_SYSTEM = "You are a connection test. Reply with exactly the word OK."
CONNECTION_USER = "Reply with OK."
SAMPLE_SYSTEM = "You are an experienced business strategist. Answer in two plain sentences."
SAMPLE_USER = "Describe a small coffee cart business that serves students in a university town."


def test_model(model, system=SAMPLE_SYSTEM, user=SAMPLE_USER, max_tokens=120):
    adapter = get_adapter(model.provider)
    request = AIRequest(
        system_prompt=system,
        user_prompt=user,
        max_output_tokens=min(max_tokens, model.max_output_tokens),
        temperature=0 if system == CONNECTION_SYSTEM else model.temperature,
        timeout=model.provider.timeout_seconds,
    )
    try:
        response = adapter.generate(model, request)
    except AIProviderError as exc:
        return {"ok": False, "category": exc.category, "detail": exc.detail}
    return {
        "ok": True,
        "text": response.text,
        "input_tokens": response.input_tokens,
        "output_tokens": response.output_tokens,
        "latency_ms": response.latency_ms,
        "cost": model.estimate_cost(response.input_tokens, response.output_tokens),
    }


def test_provider(provider):
    """Check a provider with its first active model. Saves the outcome on the provider."""
    ok, message = _test_provider(provider)
    provider.last_tested_at = timezone.now()
    provider.last_test_ok = ok
    provider.last_test_message = message[:300]
    provider.save(update_fields=["last_tested_at", "last_test_ok", "last_test_message"])
    return ok, message


def _test_provider(provider):
    if provider.auth_type != "none" and not provider.has_api_key:
        return False, "No API key is stored for this provider."
    model = provider.models.filter(is_active=True).order_by("priority", "display_name").first()
    if model is None:
        return False, "Add and activate at least one model for this provider first."
    result = test_model(model, system=CONNECTION_SYSTEM, user=CONNECTION_USER, max_tokens=16)
    if result["ok"]:
        return True, f"Connected using {model.display_name}. Reply: {result['text'][:80]}"
    return False, f"{result['category']}: {result['detail']}"
