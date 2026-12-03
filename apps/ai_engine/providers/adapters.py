"""Concrete adapters for each supported provider type, and the registry that maps types to classes."""
from .base import UNKNOWN, AIProviderError, BaseAdapter


class OpenAIChatAdapter(BaseAdapter):
    """OpenAI Chat Completions format. Also used by OpenRouter and OpenAI-compatible APIs."""

    def build_request(self, model, request):
        messages = [
            {"role": "system", "content": request.system_prompt},
            {"role": "user", "content": request.user_prompt},
        ]
        body = {
            "model": model.api_model_id,
            "messages": messages,
            "max_tokens": request.max_output_tokens,
            "temperature": request.temperature,
        }
        if request.expect_json and model.supports_json_mode:
            body["response_format"] = {"type": "json_object"}
        return "/chat/completions", body

    def parse_response(self, data):
        choices = data.get("choices") or []
        if not choices:
            return "", None, None, "no_choices"
        choice = choices[0]
        message = choice.get("message") or {}
        usage = data.get("usage") or {}
        return (
            message.get("content") or "",
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            choice.get("finish_reason") or "",
        )


class OpenAIAdapter(OpenAIChatAdapter):
    pass


class OpenRouterAdapter(OpenAIChatAdapter):
    def extra_headers(self):
        return {"X-Title": "Dovix Idea Bank"}


class OpenAICompatibleAdapter(OpenAIChatAdapter):
    pass


class AnthropicAdapter(BaseAdapter):
    def extra_headers(self):
        return {"anthropic-version": "2023-06-01"}

    def build_request(self, model, request):
        body = {
            "model": model.api_model_id,
            "max_tokens": request.max_output_tokens,
            "temperature": request.temperature,
            "system": request.system_prompt,
            "messages": [{"role": "user", "content": request.user_prompt}],
        }
        return "/messages", body

    def parse_response(self, data):
        blocks = data.get("content") or []
        text = "".join(block.get("text", "") for block in blocks if block.get("type") == "text")
        usage = data.get("usage") or {}
        return text, usage.get("input_tokens"), usage.get("output_tokens"), data.get("stop_reason") or ""


class GeminiAdapter(BaseAdapter):
    def build_request(self, model, request):
        model_id = model.api_model_id
        model_path = model_id if model_id.startswith("models/") else f"models/{model_id}"
        generation = {
            "temperature": request.temperature,
            "maxOutputTokens": request.max_output_tokens,
        }
        if request.expect_json:
            generation["responseMimeType"] = "application/json"
        body = {
            "systemInstruction": {"parts": [{"text": request.system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": request.user_prompt}]}],
            "generationConfig": generation,
        }
        return f"/{model_path}:generateContent", body

    def parse_response(self, data):
        candidates = data.get("candidates") or []
        if not candidates:
            return "", None, None, "no_candidates"
        candidate = candidates[0]
        parts = (candidate.get("content") or {}).get("parts") or []
        text = "".join(part.get("text", "") for part in parts)
        usage = data.get("usageMetadata") or {}
        return (
            text,
            usage.get("promptTokenCount"),
            usage.get("candidatesTokenCount"),
            candidate.get("finishReason") or "",
        )


ADAPTERS = {
    "openai": OpenAIAdapter,
    "openrouter": OpenRouterAdapter,
    "openai_compatible": OpenAICompatibleAdapter,
    "anthropic": AnthropicAdapter,
    "gemini": GeminiAdapter,
}


def get_adapter(provider):
    try:
        adapter_class = ADAPTERS[provider.provider_type]
    except KeyError as exc:
        raise AIProviderError(UNKNOWN, f"No adapter for provider type '{provider.provider_type}'.") from exc
    return adapter_class(provider)
