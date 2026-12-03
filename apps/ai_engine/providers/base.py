"""Provider adapter base class.

An adapter knows one provider's HTTP protocol. It never knows about features,
prompts or users. Errors are classified into a small fixed set of categories.
"""
import time
from dataclasses import dataclass

import requests

# Error categories. Only these are shown to users, and retry/fallback rules use them.
AUTH = "auth"
RATE_LIMITED = "rate_limited"
TIMEOUT = "timeout"
SERVER = "server"
BAD_REQUEST = "bad_request"
CONTENT_FILTERED = "content_filtered"
VALIDATION = "validation"
UNKNOWN = "unknown"

# Categories that may be retried on the same model, and that allow fallback to another model.
RETRYABLE = frozenset({RATE_LIMITED, TIMEOUT, SERVER, VALIDATION})

USER_MESSAGES = {
    AUTH: "The AI provider configuration needs attention. Please try again later.",
    RATE_LIMITED: "The AI service is busy right now. Please try again in a few minutes.",
    TIMEOUT: "The AI service took too long to respond. Please try again.",
    SERVER: "The AI service is temporarily unavailable. Please try again shortly.",
    BAD_REQUEST: "The request could not be processed. Please check your details and try again.",
    CONTENT_FILTERED: "The AI service could not produce a response for this input. Try rewording the details.",
    VALIDATION: "We could not finish this step just now. Your details are saved, so please try again.",
    UNKNOWN: "Something went wrong while generating the result. Please try again.",
}


@dataclass
class AIRequest:
    system_prompt: str
    user_prompt: str
    max_output_tokens: int
    temperature: float
    timeout: int
    expect_json: bool = False


@dataclass
class AIResponse:
    text: str
    input_tokens: int | None
    output_tokens: int | None
    finish_reason: str
    latency_ms: int


class AIProviderError(Exception):
    def __init__(self, category, detail=""):
        super().__init__(detail or category)
        self.category = category
        self.detail = detail


def classify_status(status_code):
    if status_code in (401, 403):
        return AUTH
    if status_code == 429:
        return RATE_LIMITED
    if status_code in (400, 404, 422):
        return BAD_REQUEST
    if status_code >= 500:
        return SERVER
    return UNKNOWN


class BaseAdapter:
    def __init__(self, provider):
        self.provider = provider

    # --- hooks implemented by each provider ---------------------------------
    def build_request(self, model, request):
        """Return (path, body) for the provider endpoint."""
        raise NotImplementedError

    def extra_headers(self):
        return {}

    def parse_response(self, data):
        """Return (text, input_tokens, output_tokens, finish_reason)."""
        raise NotImplementedError

    # --- shared behaviour ----------------------------------------------------
    def auth_headers(self):
        key = self.provider.get_api_key()
        auth = self.provider.auth_type
        if auth == "none" or not key:
            return {}
        if auth == "x_api_key":
            return {"x-api-key": key}
        if auth == "google_api_key":
            return {"x-goog-api-key": key}
        return {"Authorization": f"Bearer {key}"}

    def url(self, path):
        return self.provider.base_url.rstrip("/") + path

    def _redact(self, text):
        key = self.provider.get_api_key()
        if key:
            text = text.replace(key, "[redacted]")
        return text[:300]

    def _error_detail(self, response):
        try:
            payload = response.json()
        except ValueError:
            return f"HTTP {response.status_code}"
        error = payload.get("error")
        if isinstance(error, dict):
            message = error.get("message", "")
        else:
            message = error or payload.get("message") or ""
        return self._redact(str(message)) if message else f"HTTP {response.status_code}"

    def generate(self, model, request):
        path, body = self.build_request(model, request)
        headers = {"Content-Type": "application/json", **self.extra_headers(), **self.auth_headers()}
        started = time.monotonic()
        try:
            response = requests.post(self.url(path), headers=headers, json=body, timeout=request.timeout)
        except requests.Timeout as exc:
            raise AIProviderError(TIMEOUT, "Request timed out.") from exc
        except requests.RequestException as exc:
            raise AIProviderError(SERVER, self._redact(f"Connection failed: {type(exc).__name__}")) from exc

        latency_ms = int((time.monotonic() - started) * 1000)
        if response.status_code >= 400:
            raise AIProviderError(classify_status(response.status_code), self._error_detail(response))

        try:
            data = response.json()
        except ValueError as exc:
            raise AIProviderError(SERVER, "Provider returned a non-JSON response.") from exc

        text, input_tokens, output_tokens, finish_reason = self.parse_response(data)
        if not text:
            category = CONTENT_FILTERED if finish_reason in {"content_filter", "SAFETY"} else UNKNOWN
            raise AIProviderError(category, f"Empty response (finish reason: {finish_reason or 'none'}).")
        return AIResponse(
            text=text,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            finish_reason=finish_reason or "",
            latency_ms=latency_ms,
        )
