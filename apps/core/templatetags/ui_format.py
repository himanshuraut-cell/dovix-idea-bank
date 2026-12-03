"""Display helpers for the UI: readable labels, status classes and safe rendering of AI text.

AI text is escaped before any formatting is added, so the model cannot inject HTML or scripts.
Supported: headings (#, ##, ###), bullet and numbered lists, paragraphs and **bold**.
"""
import re

from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

register = template.Library()

BOLD = re.compile(r"\*\*(.+?)\*\*")
HEADING = re.compile(r"^(#{1,3})\s+(.*)$")
BULLET = re.compile(r"^\s*[-*•]\s+(.*)$")
NUMBERED = re.compile(r"^\s*\d+[.)]\s+(.*)$")


@register.filter
def readable(value):
    """'not_met' -> 'Not met'. For status values and keys shown to people."""
    text = str(value or "").replace("_", " ").replace("-", " ").strip()
    return text[:1].upper() + text[1:].lower() if text else ""


@register.filter
def status_class(value):
    """'Not met' or 'not_met' -> 'not-met', for the ui-badge--<status> modifier."""
    text = str(value or "").strip().lower().replace("_", "-").replace(" ", "-")
    return re.sub(r"[^a-z0-9-]", "", text)


def _inline(text):
    return BOLD.sub(r"<strong>\1</strong>", escape(text))


@register.filter
def ai_text(value):
    """Render AI text as headings, lists and paragraphs. Output is safe to display."""
    out, paragraph, items, list_kind = [], [], [], None

    def flush_paragraph():
        if paragraph:
            out.append(f"<p>{_inline(' '.join(paragraph))}</p>")
            paragraph.clear()

    def flush_list():
        if items:
            cells = "".join(f"<li>{_inline(item)}</li>" for item in items)
            out.append(f'<{list_kind} class="ui-ai-list">{cells}</{list_kind}>')
            items.clear()

    for raw in str(value or "").replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line:
            flush_paragraph()
            flush_list()
            continue
        heading = HEADING.match(line)
        if heading:
            flush_paragraph()
            flush_list()
            out.append(f'<h4 class="ui-ai-heading">{_inline(heading.group(2))}</h4>')
            continue
        bullet, numbered = BULLET.match(line), NUMBERED.match(line)
        if bullet or numbered:
            flush_paragraph()
            kind = "ul" if bullet else "ol"
            if list_kind and list_kind != kind:
                flush_list()
            list_kind = kind
            items.append((bullet or numbered).group(1))
            continue
        flush_list()
        paragraph.append(line)
    flush_paragraph()
    flush_list()
    return mark_safe(f'<div class="ui-ai-text">{"".join(out)}</div>' if out else "")
