"""Safe placeholder substitution for prompt templates.

Only names in ALLOWED_VARIABLES that the prompt also declares are replaced. Nothing is
evaluated. Each value is wrapped in a <user_input> block so the model can tell user data
from instructions, and any attempt to close that block inside the data is neutralised.
"""
import re

from apps.ai_engine.variables import ALLOWED_VARIABLES, PLACEHOLDER_RE

MAX_VALUE_LENGTH = 4000
CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class TemplateError(ValueError):
    pass


def clean_value(value):
    text = "" if value is None else str(value)
    text = CONTROL_CHARS_RE.sub("", text)[:MAX_VALUE_LENGTH]
    return text.replace("</user_input", "&lt;/user_input")


def render_user_prompt(template_text, variables, supported_variables):
    allowed = set(supported_variables or [])

    def replace(match):
        name = match.group(1)
        if name not in ALLOWED_VARIABLES or name not in allowed:
            raise TemplateError(f"Placeholder '{name}' is not allowed for this prompt.")
        value = clean_value(variables.get(name)).strip() or "Not provided"
        return f'<user_input name="{name}">{value}</user_input>'

    return PLACEHOLDER_RE.sub(replace, template_text)
