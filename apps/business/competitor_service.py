"""Competitor monitoring: add, check, compare snapshots, discover and analyse.

Django decides what is read, what is saved and what counts as a change. The AI only suggests candidates and
writes a review of facts that Django has already collected. Nothing is saved as a fact unless a page was read.
"""
from datetime import timedelta

import requests
from django.db.models import Q
from django.utils import timezone

from apps.ai_engine import features as F
from apps.ai_engine.models import AIGenerationJob
from apps.ai_engine.services.generation import FeatureUnavailable, run_feature
from apps.ai_engine.services.limits import GenerationBlocked
from apps.ai_engine.services.subjects import user_subject

from . import competitor_fetch as fetching
from .competitor_fetch import FetchError, RobotsBlocked
from .models import (
    Competitor,
    CompetitorAnalysis,
    CompetitorChange,
    CompetitorSnapshot,
    MonitoringSettings,
)
from .notify import competitor_changed

CHANGE_WINDOW_DAYS = 30
MAX_DISCOVERED = 8
MAX_ANALYSIS_ITEMS = 6


class CompetitorProblem(Exception):
    """A user-facing reason why something could not be done."""


def add_competitor(execution, name, website, location="", notes="", check_every_days=None,
                   source=Competitor.Source.MANUAL, created_by=None):
    settings_row = MonitoringSettings.load()
    if execution.competitors.count() >= settings_row.max_competitors_per_business:
        raise CompetitorProblem(
            f"You can monitor up to {settings_row.max_competitors_per_business} competitors per business.")
    try:
        url = fetching.validate_url(website)
    except FetchError as exc:
        raise CompetitorProblem(str(exc)) from exc
    if execution.competitors.filter(website=url).exists():
        raise CompetitorProblem("This website is already on your list.")
    name = " ".join((name or "").split())[:120]
    if not name:
        raise CompetitorProblem("Enter the competitor's name.")
    return Competitor.objects.create(
        execution=execution, name=name, website=url, location=" ".join((location or "").split())[:120],
        notes=" ".join((notes or "").split())[:300], source=source,
        check_every_days=check_every_days or settings_row.default_check_days,
        next_check_at=timezone.now(), created_by=created_by,
    )


def _changes_between(previous, current):
    """Compare two read snapshots. Returns (kind, detail, significant) tuples; empty for a first read."""
    if previous is None:
        return []
    changes = []
    if previous.title != current.title and current.title:
        changes.append((CompetitorChange.Kind.TITLE, f"Page title is now \"{current.title[:120]}\".", False))
    old_prices, new_prices = set(previous.prices), set(current.prices)
    if old_prices != new_prices:
        now_text = ", ".join(sorted(new_prices)[:6]) or "none found"
        was_text = ", ".join(sorted(old_prices)[:6]) or "none found"
        changes.append((CompetitorChange.Kind.PRICE, f"Prices now: {now_text} (was {was_text}).", True))
    old_offers, new_offers = set(previous.offers), set(current.offers)
    if old_offers != new_offers:
        added = [o for o in current.offers if o not in old_offers]
        if added:
            changes.append((CompetitorChange.Kind.OFFER, f"New offer: \"{added[0][:200]}\"", True))
        else:
            changes.append((CompetitorChange.Kind.OFFER, "An offer was removed from the page.", True))
    new_headings = [h for h in current.headings if h not in previous.headings]
    if new_headings:
        changes.append((CompetitorChange.Kind.HEADING, f"New headings: {'; '.join(new_headings[:3])}", False))
    if not changes and previous.content_hash != current.content_hash:
        changes.append((CompetitorChange.Kind.CONTENT, "The page text changed.", False))
    return changes


def check_competitor(competitor):
    """Read one competitor's website and record the result. Returns the snapshot, or None if checked recently."""
    settings_row = MonitoringSettings.load()
    now = timezone.now()
    if competitor.last_checked_at and now - competitor.last_checked_at < timedelta(
            hours=settings_row.min_check_interval_hours):
        return None
    previous = competitor.snapshots.filter(status=CompetitorSnapshot.Status.OK).first()
    timeout = settings_row.fetch_timeout_seconds
    max_bytes = settings_row.max_page_kilobytes * 1024
    snapshot = None
    try:
        page = fetching.fetch_page(competitor.website, timeout=timeout, max_bytes=max_bytes)
    except RobotsBlocked as exc:
        snapshot = CompetitorSnapshot.objects.create(competitor=competitor, status=CompetitorSnapshot.Status.BLOCKED,
                                                     message=str(exc)[:300])
        competitor.verification = Competitor.Verification.BLOCKED
    except (FetchError, requests.RequestException) as exc:
        message = str(exc) if isinstance(exc, FetchError) else "The website could not be reached."
        snapshot = CompetitorSnapshot.objects.create(competitor=competitor, status=CompetitorSnapshot.Status.ERROR,
                                                     message=message[:300])
        competitor.verification = Competitor.Verification.UNREACHABLE
    else:
        if page.status_code >= 400:
            snapshot = CompetitorSnapshot.objects.create(
                competitor=competitor, status=CompetitorSnapshot.Status.ERROR,
                message=f"The website answered with HTTP {page.status_code}.")
            competitor.verification = Competitor.Verification.UNREACHABLE
        else:
            facts = fetching.extract(page.html)
            snapshot = CompetitorSnapshot.objects.create(
                competitor=competitor, status=CompetitorSnapshot.Status.OK, final_url=page.final_url[:300],
                title=facts["title"], meta_description=facts["meta_description"],
                content_hash=facts["content_hash"], prices=facts["prices"], offers=facts["offers"],
                headings=facts["headings"], excerpt=facts["excerpt"], message="",
            )
            competitor.verification = Competitor.Verification.VERIFIED
            changes = _changes_between(previous, snapshot)
            for kind, detail, significant in changes:
                CompetitorChange.objects.create(competitor=competitor, snapshot=snapshot, kind=kind,
                                                detail=detail[:400], significant=significant)
            significant = [c for c in changes if c[2]]
            if significant:
                competitor_changed(competitor, snapshot, [detail for _kind, detail, _s in significant])
    competitor.last_checked_at = now
    competitor.next_check_at = now + timedelta(days=competitor.check_every_days)
    competitor.save(update_fields=["verification", "last_checked_at", "next_check_at", "updated_at"])
    return snapshot


def run_due_checks():
    """Check the competitors that are due. Used by the scheduled task. Returns how many were read."""
    settings_row = MonitoringSettings.load()
    now = timezone.now()
    recently = now - timedelta(hours=settings_row.min_check_interval_hours)
    due = (Competitor.objects.filter(is_active=True, next_check_at__lte=now)
           .filter(Q(last_checked_at__isnull=True) | Q(last_checked_at__lte=recently))
           .select_related("execution__owner", "execution__roadmap")
           .order_by("next_check_at")[: settings_row.max_pages_per_run])
    checked = 0
    for competitor in due:
        if check_competitor(competitor) is not None:
            checked += 1
    return checked


def _discovery_items(raw):
    if not isinstance(raw, list):
        return []
    items, seen = [], set()
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        try:
            website = fetching.validate_url(entry.get("website", ""))
        except FetchError:
            continue
        if website in seen:
            continue
        seen.add(website)
        name = " ".join(str(entry.get("name", "")).split())[:120]
        if not name:
            continue
        items.append({
            "name": name,
            "website": website,
            "location": " ".join(str(entry.get("location", "")).split())[:120],
            "why": " ".join(str(entry.get("why_relevant", "")).split())[:250],
        })
        if len(items) == MAX_DISCOVERED:
            break
    return items


def discover(execution):
    """Ask the AI for real competitors. Each suggestion is saved as unverified until its website is read."""
    variables = {
        "business_name": execution.name,
        "business_description": str((execution.roadmap.inputs or {}).get("business_description", ""))[:1500],
        "industry": str((execution.roadmap.inputs or {}).get("industry", ""))[:200],
        "country": str((execution.roadmap.inputs or {}).get("country", ""))[:200],
        "state": str((execution.roadmap.inputs or {}).get("state", ""))[:200],
        "target_audience": str((execution.roadmap.inputs or {}).get("target_audience", ""))[:500],
    }
    try:
        job = run_feature(F.COMPETITOR_DISCOVERY, variables, user_subject(execution.owner),
                          owner=execution.owner, enforce_limits=True)
    except (FeatureUnavailable, GenerationBlocked) as exc:
        raise CompetitorProblem(str(exc)) from exc
    if job.status != AIGenerationJob.Status.SUCCEEDED:
        raise CompetitorProblem(job.error_message or "Competitor suggestions could not be created.")
    added = 0
    for item in _discovery_items((job.result or {}).get("competitors")):
        try:
            add_competitor(execution, item["name"], item["website"], location=item["location"],
                           notes=f"Suggested by AI, not yet checked. {item['why']}".strip(),
                           source=Competitor.Source.AI, created_by=None)
        except CompetitorProblem:
            continue
        added += 1
    return added


def _items(raw, detail_key, extra_key=None):
    if not isinstance(raw, list):
        return []
    cleaned = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        title = " ".join(str(entry.get("title", "")).split())[:200]
        detail = " ".join(str(entry.get(detail_key, "")).split())[:1000]
        if not title:
            continue
        item = {"title": title, "detail": detail}
        if extra_key:
            item[extra_key] = " ".join(str(entry.get(extra_key, "")).split())[:120]
        cleaned.append(item)
        if len(cleaned) == MAX_ANALYSIS_ITEMS:
            break
    return cleaned


def analyse(execution, user=None):
    """AI review of the monitored competitors, built from facts Django has read."""
    competitors = list(execution.competitors.filter(is_active=True))
    if not competitors:
        raise CompetitorProblem("Add or suggest at least one competitor first.")
    lines = []
    for competitor in competitors:
        snapshot = competitor.snapshots.filter(status=CompetitorSnapshot.Status.OK).first()
        if snapshot is None:
            lines.append(f"- {competitor.name} ({competitor.website}): not read yet.")
            continue
        offers = "; ".join(snapshot.offers[:3]) if snapshot.offers else "none found"
        lines.append(f"- {competitor.name} ({competitor.website}): title \"{snapshot.title}\"; prices "
                     f"{', '.join(snapshot.prices) or 'none found'}; offers: {offers}.")
    since = timezone.now() - timedelta(days=CHANGE_WINDOW_DAYS)
    changes = (CompetitorChange.objects.filter(competitor__execution=execution, created_at__gte=since)
               .select_related("competitor")[:20])
    variables = {
        "business_name": execution.name,
        "business_description": str((execution.roadmap.inputs or {}).get("business_description", ""))[:1500],
        "competitor_summary": "\n".join(lines),
        "competitor_changes": "\n".join(f"- {c.competitor.name}: {c.detail}" for c in changes)
        or "No changes in the last 30 days.",
    }
    try:
        job = run_feature(F.COMPETITOR_ANALYSIS, variables, user_subject(execution.owner),
                          owner=execution.owner, enforce_limits=True)
    except (FeatureUnavailable, GenerationBlocked) as exc:
        raise CompetitorProblem(str(exc)) from exc
    if job.status != AIGenerationJob.Status.SUCCEEDED:
        raise CompetitorProblem(job.error_message or "The competitor review could not be created.")
    result = job.result or {}
    return CompetitorAnalysis.objects.create(
        execution=execution, competitor_count=len(competitors),
        threats=_items(result.get("threats"), "detail", "competitor"),
        opportunities=_items(result.get("opportunities"), "detail"),
        recommendations=_items(result.get("recommendations"), "detail"),
        created_by=user,
    )
