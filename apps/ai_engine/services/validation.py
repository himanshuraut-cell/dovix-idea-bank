"""Parsing, schema validation and sanitising of AI responses. AI output is treated as untrusted."""
import json
import re

from jsonschema import Draft202012Validator

from .templating import CONTROL_CHARS_RE

TAG_RE = re.compile(r"<[^>]*>")
FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)
MAX_STRING_LENGTH = 5000
MAX_ITEMS = 100


class ResponseInvalid(Exception):
    pass


def extract_json(text):
    if not text or not text.strip():
        raise ResponseInvalid("The response was empty.")
    cleaned = text.strip()
    fenced = FENCE_RE.match(cleaned)
    if fenced:
        cleaned = fenced.group(1)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        raise ResponseInvalid("No JSON object was found in the response.")
    try:
        data = json.loads(cleaned[start:end + 1])
    except json.JSONDecodeError as exc:
        raise ResponseInvalid("The response was not valid JSON.") from exc
    if not isinstance(data, dict):
        raise ResponseInvalid("The response must be a JSON object.")
    return data


def schema_errors(data, schema):
    """Compact, readable schema errors. Missing keys are listed together, with the keys that were returned,
    so an administrator can see whether the model renamed fields."""
    errors = sorted(Draft202012Validator(schema).iter_errors(data), key=lambda e: list(e.path))
    messages = []
    for error in errors[:10]:
        location = "/".join(str(part) for part in error.path) or "root"
        if error.validator == "required" and isinstance(error.instance, dict):
            missing = [key for key in error.validator_value if key not in error.instance]
            returned = ", ".join(sorted(error.instance.keys()))[:200]
            messages.append(f"{location} missing [{', '.join(missing)}]; returned keys [{returned}]")
        else:
            messages.append(f"{location}: {error.message}")
    return messages


def sanitize(value):
    """Remove markup and control characters from strings, and cap sizes. Structure is kept."""
    if isinstance(value, str):
        text = CONTROL_CHARS_RE.sub("", TAG_RE.sub("", value)).strip()
        return text[:MAX_STRING_LENGTH]
    if isinstance(value, list):
        return [sanitize(item) for item in value[:MAX_ITEMS]]
    if isinstance(value, dict):
        return {str(key)[:100]: sanitize(item) for key, item in value.items()}
    return value


def _label(key):
    text = str(key).replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def _as_text(value):
    """Readable text for a list or object the model returned where a single text value was expected."""
    if isinstance(value, dict):
        return "; ".join(f"{_label(key)}: {_as_text(item)}" for key, item in value.items() if item not in (None, ""))
    if isinstance(value, list):
        return "; ".join(_as_text(item) for item in value if item not in (None, ""))
    return str(value)


LABEL_KEYS = ("item", "heading", "name", "metric", "task", "requirement")
TEXT_KEYS = ("estimate", "content", "target_note", "why_it_applies", "description")


TEXT_KEY_PREFERENCE = ("title", "item", "metric", "name", "heading", "content", "text")


def _text_key(item_schema):
    """The field a plain sentence should be stored in for a list of objects."""
    required = item_schema.get("required") or []
    if required:
        return required[0]
    props = item_schema.get("properties", {})
    return next((k for k in TEXT_KEY_PREFERENCE if k in props), next(iter(props), "text"))


def _dict_to_list(value, item_schema):
    """A list was expected but an object came back, e.g. a cost breakdown. Each key becomes one entry,
    shaped to the item schema: the key is the label and the value is the text."""
    props = item_schema.get("properties", {}) if isinstance(item_schema, dict) else {}
    label_key = next((k for k in LABEL_KEYS if k in props), None)
    text_key = next((k for k in TEXT_KEYS if k in props), None)
    entries = []
    for key, item in value.items():
        entry = {}
        for prop, spec in props.items():
            choices = spec.get("enum") if isinstance(spec, dict) else None
            if choices:
                entry[prop] = "estimate" if "estimate" in choices else choices[0]
        if "basis" in props and "basis" not in entry:
            entry["basis"] = "estimate"
        if label_key:
            entry[label_key] = _label(key)
        if text_key:
            entry[text_key] = _as_text(item)
        if label_key or text_key:
            entries.append(entry)
    return entries


# Names models often use instead of the schema's name, tried in order.
SYNONYMS = {
    "title": ["name", "gap", "heading", "label", "item", "task", "headline", "subject", "metric", "requirement"],
    "name": ["title", "item", "label", "heading", "requirement"],
    "heading": ["title", "name", "label"],
    "item": ["name", "title", "label"],
    "description": ["details", "detail", "summary", "text", "explanation", "content", "reason"],
    "content": ["description", "details", "text", "summary", "explanation"],
}
# When a required text field has no similar field, the item's own sentence is used, in this order.
TEXT_FALLBACK = ["description", "summary", "content", "details", "text", "explanation", "reason"]


def _fill_required(item, item_schema):
    """Fill a missing required text field from a similar field, or from the item's own text, and cut text to
    the schema's length limit. Only text is filled, so no numbers or choices are invented."""
    if not isinstance(item, dict) or not isinstance(item_schema, dict):
        return item
    props = item_schema.get("properties", {})
    filled = dict(item)
    for key, spec in props.items():
        if isinstance(filled.get(key), str) and isinstance(spec, dict) and spec.get("maxLength"):
            filled[key] = filled[key][:spec["maxLength"]]
    # A reply with only a couple of fields is too thin to repair safely, so it is left for the retry.
    if len(item) < max(2, 0.4 * len(props)):
        return filled
    for key in item_schema.get("required", []) or []:
        spec = props.get(key, {})
        if key in filled and filled[key] not in (None, ""):
            continue
        if not isinstance(spec, dict) or spec.get("type") != "string":
            continue
        limit = spec.get("maxLength", 300)
        source = next((name for name in SYNONYMS.get(key, []) if isinstance(filled.get(name), str)
                       and filled[name].strip()), None)
        text = filled[source] if source else None
        if text is None:
            text = next((filled[name] for name in TEXT_FALLBACK if isinstance(filled.get(name), str)
                         and filled[name].strip()), None)
        if text is None:
            text = next((v for v in filled.values() if isinstance(v, str) and v.strip()), None)
        if text is not None:
            filled[key] = text.strip()[:limit]
    return filled


def response_instructions(schema):
    """Plain-language list of the field names the reply must use, built from the schema."""
    if not isinstance(schema, dict):
        return ""
    props = schema.get("properties", {})
    lines = ["Reply with one JSON object that uses exactly these field names:"]
    lines.append("- Top-level fields: " + ", ".join(schema.get("required", []) or list(props)) + ".")
    for key, spec in props.items():
        if not isinstance(spec, dict):
            continue
        if spec.get("type") == "array" and isinstance(spec.get("items"), dict):
            item = spec["items"]
            fields = item.get("required") or list(item.get("properties", {}))[:6]
            if fields:
                lines.append(f"- {key}: a list of objects, each with these fields: {', '.join(fields)}.")
        if spec.get("enum"):
            lines.append(f"- {key} must be one of: {', '.join(str(c) for c in spec['enum'])}.")
    return "\n".join(lines)


def match_choice(value, choices):
    """Map a model's wording onto one of the allowed choices, e.g. "medium (assumption)" -> "medium".

    Only the wording is matched; nothing is invented. Returns None when no allowed choice is recognisable.
    """
    text = str(value).strip().lower()
    options = [c for c in choices if isinstance(c, str)]
    for option in options:
        if option.lower() == text:
            return option
    # The first word or phrase before any note, such as "(assumption)", " - ", ":" or ",".
    lead = re.split(r"\s*(?:\(|\[|-|:|,|;|/)\s*", text)[0].strip()
    for option in options:
        if option.lower() == lead:
            return option
    words = set(re.findall(r"[a-z]+", text))
    hits = [option for option in options if option.lower() in words]
    return hits[0] if len(hits) == 1 else None


def coerce_types(value, schema):
    """Adapt harmless shape differences before validation.

    Models sometimes return a list where the schema asks for one text value (for example a
    target audience given as three phrases). Such lists are joined into one string. Nothing else changes.
    """
    if not isinstance(schema, dict):
        return value
    choices = schema.get("enum")
    if choices and isinstance(value, str):
        matched = match_choice(value, choices)
        if matched is not None:
            return matched
    expected = schema.get("type")
    if expected == "string" and isinstance(value, (list, dict)):
        return _as_text(value)
    if expected in ("number", "integer") and isinstance(value, str):
        cleaned = value.replace(",", "").strip().lstrip("₹$€£").strip()
        try:
            number = float(cleaned)
        except ValueError:
            return value
        return int(number) if expected == "integer" and number.is_integer() else number
    if expected == "object" and isinstance(value, dict):
        props = schema.get("properties", {})
        value = _fill_required(value, schema)
        return {key: coerce_types(item, props[key]) if key in props else item for key, item in value.items()}
    if expected == "array" and isinstance(value, list):
        item_schema = schema.get("items", {})
        if isinstance(item_schema, dict) and item_schema.get("type") == "object":
            # A plain sentence where an object was expected: keep the text under the first required field.
            key = _text_key(item_schema)
            value = [{key: item} if isinstance(item, str) else item for item in value]
        return [coerce_types(_fill_required(item, item_schema), item_schema) for item in value]
    if expected == "array" and isinstance(value, dict):
        return _dict_to_list(value, schema.get("items", {}))
    if expected == "array" and isinstance(value, str):
        # A single sentence where a list was expected, e.g. assumptions given as one string.
        item_schema = schema.get("items", {})
        if isinstance(item_schema, dict) and item_schema.get("type") == "object":
            return coerce_types([value], schema)
        return [value] if value.strip() else []
    return value


def parse_and_validate(text, schema):
    data = coerce_types(extract_json(text), schema)
    errors = schema_errors(data, schema)
    if errors:
        raise ResponseInvalid("Schema mismatch: " + "; ".join(errors))
    return sanitize(data)
