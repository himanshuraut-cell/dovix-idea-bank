# AI Engine Design

This document is the design for Development Step 2. Nothing here is implemented yet except where noted in the progress file.

## 1. Principles

- **Configuration, not code.** Providers, keys, models, prompts, schemas and feature assignments are database records managed in Django Admin. Views and services read them at request time.
- **One model per feature or phase.** A feature names exactly one primary model and at most one fallback. Nothing is broadcast to every enabled model.
- **Untrusted output.** Every AI response is parsed, validated against a schema, sanitised and only then saved.
- **Deterministic maths.** Financial projections and break-even values are computed in Python from stated assumptions. The model is asked for the assumptions, not for the arithmetic.
- **No secrets in output.** Keys never appear in logs, templates, JavaScript, error messages or exported files.

## 2. Components

```
ai_engine/
├── providers/
│   ├── base.py            ProviderAdapter interface, AIRequest, AIResponse, error types
│   ├── openai.py          OpenAI Chat/Responses API
│   ├── gemini.py          Google Gemini generateContent
│   ├── anthropic.py       Anthropic Messages API
│   ├── openrouter.py      OpenRouter (OpenAI-compatible)
│   ├── openai_compatible.py  Any base URL that speaks the OpenAI chat format
│   └── registry.py        provider_type -> adapter class
├── services/
│   ├── template_render.py Safe placeholder substitution
│   ├── schema_validate.py JSON parsing, schema validation, sanitising
│   ├── limits.py          Guest and user limits, daily caps, spend caps
│   ├── generation.py      Orchestrates the nine-step workflow
│   └── fallback.py        Retry and fallback decisions
├── crypto.py              Fernet encrypt/decrypt for API keys
├── models.py  admin.py  tests/
```

## 3. Provider adapters

Each adapter implements:

```python
class ProviderAdapter:
    def test_connection(self, provider) -> ConnectionResult
    def generate(self, provider, model, request: AIRequest) -> AIResponse
```

- `AIRequest` holds the rendered system prompt, the rendered user prompt, `max_output_tokens`, `temperature`, `timeout` and `expect_json`.
- `AIResponse` holds the text, the token usage (input and output), finish reason and latency.
- Adapters translate these into each provider's API. They do not know about features or prompts.
- Errors are classified: `auth`, `rate_limited`, `timeout`, `server`, `bad_request`, `content_filtered`, `unknown`. Only `rate_limited`, `timeout` and `server` are retried.
- `AIProvider.auth_type` controls how the key is sent (bearer header, `x-api-key`, or query key for Gemini).
- A new provider type requires one adapter class and one registry entry. Models are added from the admin with no code change.

Adding a model to an existing provider is data only.

## 4. Credentials

- API keys are encrypted with Fernet using `FIELD_ENCRYPTION_KEY`. The database stores ciphertext.
- The admin form accepts a new key and never displays the stored one. It shows a masked hint (last 4 characters) only.
- Decryption happens inside the adapter call and the plaintext is not stored on any object.
- Migrating to a secret manager later means replacing the `secret` field with a reference. The adapter interface stays the same.

## 5. Test Connection

`AIProvider` admin has a **Test connection** action that calls `test_connection()`. It sends a tiny fixed request, reports success or the classified error, and records the result and timestamp. The key is not shown in the message.

`AIModel` admin has a **Test model** action. It runs a fixed sample prompt through the configured model and shows the raw response, token usage and latency. It is staff-only and rate-limited.

## 6. Prompts

- `PromptTemplate` holds the system and user text, supported variables and the response schema.
- Placeholders use `{{name}}`. Substitution only accepts names from the approved variable list. Unknown placeholders are left as errors during validation and are never evaluated. There is no template engine execution.
- Substituted values are length-limited and wrapped as delimited user data (for example in `<user_input name="business_description">` blocks). System text tells the model to treat that block as data, not as instructions. This is the main prompt-injection mitigation.
- Each save creates a `PromptVersion`. Restoring copies an old version into the live template as a new version.
- **Preview rendered prompt** shows the final text with sample or chosen inputs.
- **Preview response** runs the prompt and validates the result against the schema without saving a user result.
- Changes take effect on the next request because prompts are read from the database.

## 7. Response schemas

- `AIResponseSchema` stores a JSON Schema document per feature or phase, for example `IDEA_DISCOVERY`, `IDEA_VALIDATION`, `ROADMAP_PHASE_1` to `ROADMAP_PHASE_5`.
- Validation steps: parse JSON (tolerating a fenced block), check types and required fields, enforce length and item limits, strip disallowed HTML tags and control characters, and reject unexpected top-level keys.
- Validation failures are recorded with a reason and may trigger one retry with a corrective instruction.
- Scores in validation reports must include `reasoning` and `assumptions`. The schema enforces this.
- Each claim in a report carries a `basis` field: `verified`, `assumption` or `estimate`. The UI shows these labels.

## 8. Feature configuration and workflow

`AIFeatureConfiguration` maps a feature identifier to the model, fallback, prompt, schema and limits. Seeded identifiers:

`IDEA_DISCOVERY`, `IDEA_VALIDATION`, `ROADMAP_PHASE_1` ... `ROADMAP_PHASE_5`.

Workflow for each request:

1. Validate the submitted form.
2. Check guest or user limits, daily cap and spend cap. Reject early with a clear message if any is exceeded.
3. Identify the feature and load its active configuration. If the feature is disabled, stop.
4. Load the primary model and its provider. Load the active prompt and schema.
5. Render the prompt with the approved variables.
6. Create an `AIGenerationJob` (status `queued`). Duplicate protection: if a job for the same owner, feature and input hash is already queued or running, return that job instead of creating another.
7. Call the adapter with the configured timeout.
8. Parse and validate the response.
9. On a retryable error, retry up to the configured limit with backoff. Then, if the error is retryable or validation failed, call the fallback model once.
10. Record an `AIRequestLog` for every attempt (provider, model, prompt version, tokens, latency, outcome). Log no prompt text or keys.
11. Save the validated result. Mark the job `succeeded` or `failed` with an error category.
12. Show the result through templates.

Guests and users share the workflow. The only difference is the owner and the limit that applies.

## 9. Limits and cost controls

- Guest limits are counted per session (hashed key) and by client IP as a backstop. Registered users are counted per account.
- Limits are per feature. Counts reset on a daily window defined in `PlatformSettings`.
- Daily total cap: all AI requests in a day. Once it is reached, generation pauses with a message.
- Spend cap: estimated cost is computed from token usage and the model's configured prices. When the monthly cap is reached, generation pauses.
- Estimated cost is labelled as an estimate. Actual billing comes from the provider.
- Failed requests count toward attempts but are not charged to the user's usage.

## 10. Roadmap generation (Step 5)

- Phase 1 runs first. Phases 2 to 5 receive a compact summary of earlier phases (`previous_phase_context`) so the plan stays consistent.
- Each phase is a separate `AIGenerationJob` and a separate Celery task.
- Progress messages reflect real job states: analysing, generating phase N, preparing the final roadmap. No fake percentages.
- A failed phase can be retried alone. Completed phases are not regenerated.
- Partial roadmaps are saved and shown with the failed phases marked.

## 11. Admin reporting (Section F)

The usage dashboard is calculated from `AIRequestLog` and `AIUsageRecord` using aggregate queries. It shows total, successful and failed requests; guest versus user split; input and output tokens; estimated spend; most used models and features; and average latency. No numbers are hard-coded.

## 12. Open design questions

- **Default models.** The seed command will not assume a model ID that may not exist. Administrators enter the model IDs they have access to.
- **Gemini and Anthropic specifics.** Exact request shapes are confirmed against current provider documentation during Step 2 implementation.
- **Token pricing source.** Prices are entered by the administrator. The system does not fetch prices automatically.
