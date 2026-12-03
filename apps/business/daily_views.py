import logging
from datetime import date

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST, require_http_methods
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from apps.core.flags import is_enabled, require_feature
from apps.core.models import PlatformSettings
from apps.core.seo import seo_context

from . import daily_plan
from .models import BusinessExecution, BusinessExecutionPreferences, DailyActionItem, DailyActionPlan
from .task_rules import TaskRuleError

logger = logging.getLogger(__name__)
PLAN_UNAVAILABLE = ("The plan generator is not running. Start the Celery worker, or set "
                    "CELERY_TASK_ALWAYS_EAGER=1 for local use, then try again.")
WEEKDAYS = [("1", "Mon"), ("2", "Tue"), ("3", "Wed"), ("4", "Thu"), ("5", "Fri"), ("6", "Sat"), ("7", "Sun")]


class PreferencesForm(forms.Form):
    working_hours_per_day = forms.DecimalField(label="Working hours per day", min_value=0.25, max_value=16,
                                               max_digits=4, decimal_places=2,
                                               widget=forms.NumberInput(attrs={"class": "form-input", "step": "0.25"}))
    working_days = forms.MultipleChoiceField(label="Working days", choices=WEEKDAYS,
                                             widget=forms.CheckboxSelectMultiple)
    timezone = forms.CharField(label="Your timezone", max_length=60,
                               widget=forms.TextInput(attrs={"class": "form-input"}),
                               help_text="For example Asia/Kolkata or Europe/London.")
    auto_generation_enabled = forms.BooleanField(label="Create a plan automatically each day", required=False)
    generation_time = forms.TimeField(label="Automatic plan time",
                                      widget=forms.TimeInput(attrs={"class": "form-input", "type": "time"}))
    notify_when_ready = forms.BooleanField(label="Tell me when a plan is ready", required=False)

    def clean_timezone(self):
        name = self.cleaned_data["timezone"].strip()
        try:
            ZoneInfo(name)
        except ZoneInfoNotFoundError as exc:
            raise forms.ValidationError("Choose a timezone name such as Asia/Kolkata.") from exc
        return name


def _owned(request, pk):
    return get_object_or_404(BusinessExecution.objects.select_related("roadmap"), pk=pk, owner=request.user)


def _today(prefs):
    return daily_plan.local_now(prefs).date()


def _todays_plan(execution, today):
    return DailyActionPlan.objects.filter(execution=execution, plan_date=today).order_by("-created_at").first()


@login_required
@require_feature("DAILY_ACTION_PLAN")
@require_http_methods(["GET"])
def plan_page(request, pk):
    execution = _owned(request, pk)
    prefs = daily_plan.preferences_for(execution)
    today = _today(prefs)
    plan = _todays_plan(execution, today)
    items = list(plan.items.select_related("task")) if plan else []
    active = [i for i in items if i.status in (DailyActionItem.Status.PENDING,)]
    done = [i for i in items if i.status == DailyActionItem.Status.COMPLETED or
            (i.task and i.task.status == "completed")]
    suggestions = [i for i in items if i.status == DailyActionItem.Status.SUGGESTION]
    refreshes_left = max(0, PlatformSettings.load().daily_plan_refreshes_per_day
                         - daily_plan.refreshes_today(execution, today))
    initial = {
        "working_hours_per_day": prefs.working_hours_per_day,
        "working_days": list(prefs.working_days),
        "timezone": prefs.timezone,
        "auto_generation_enabled": prefs.auto_generation_enabled,
        "generation_time": prefs.generation_time,
        "notify_when_ready": prefs.notify_when_ready,
    }
    context = {
        "execution": execution,
        "prefs": prefs,
        "today": today,
        "plan": plan,
        "active_items": active,
        "done_items": done,
        "suggestions": suggestions,
        "estimated_total": sum(i.estimated_minutes for i in active),
        "previous_plans": DailyActionPlan.objects.filter(execution=execution).exclude(pk=plan.pk if plan else 0)[:10],
        "refreshes_left": refreshes_left,
        "auto_enabled": is_enabled("AUTOMATIC_DAILY_PLANS"),
        "form": PreferencesForm(initial=initial),
        **seo_context("Today's plan", noindex=True),
    }
    return render(request, "business/daily_plan.html", context)


@login_required
@require_feature("DAILY_ACTION_PLAN")
@require_POST
def plan_generate(request, pk):
    from .tasks import generate_daily_plan

    execution = _owned(request, pk)
    prefs = daily_plan.preferences_for(execution)
    today = _today(prefs)
    limit = PlatformSettings.load().daily_plan_refreshes_per_day
    if daily_plan.refreshes_today(execution, today) >= limit:
        messages.error(request, f"You have used today's {limit} plan refreshes. Try again tomorrow.")
        return redirect("business:daily_plan", pk=execution.pk)
    if DailyActionPlan.objects.filter(execution=execution, plan_date=today,
                                      status__in=["queued", "generating"]).exists():
        messages.info(request, "A plan is already being created for today.")
        return redirect("business:daily_plan", pk=execution.pk)
    plan = daily_plan.create_plan(execution, today, automatic=False)
    try:
        generate_daily_plan.delay(plan.pk)
    except Exception:  # noqa: BLE001 - broker or worker not reachable
        logger.exception("Could not queue daily plan %s", plan.pk)
        plan.status = DailyActionPlan.Status.FAILED
        plan.error_message = PLAN_UNAVAILABLE
        plan.save(update_fields=["status", "error_message", "updated_at"])
        messages.error(request, PLAN_UNAVAILABLE)
        return redirect("business:daily_plan", pk=execution.pk)
    messages.success(request, "Creating today's plan.")
    return redirect("business:daily_plan", pk=execution.pk)


def _item_or_404(execution, item_pk):
    try:
        return DailyActionItem.objects.select_related("plan", "task").get(pk=item_pk, plan__execution=execution)
    except DailyActionItem.DoesNotExist as exc:
        raise Http404 from exc


@login_required
@require_feature("DAILY_ACTION_PLAN")
@require_POST
def plan_item_action(request, pk, item_pk):
    execution = _owned(request, pk)
    item = _item_or_404(execution, item_pk)
    action = request.POST.get("action", "")
    try:
        if action == "complete":
            daily_plan.complete_item(item, actor=request.user)
            messages.success(request, "Marked done.")
        elif action == "skip":
            daily_plan.set_item_status(item, DailyActionItem.Status.SKIPPED)
            messages.success(request, "Skipped for today.")
        elif action == "reschedule":
            daily_plan.set_item_status(item, DailyActionItem.Status.RESCHEDULED)
            messages.success(request, "Moved out of today. The task stays open.")
        elif action == "accept":
            task = daily_plan.accept_suggestion(item, actor=request.user)
            messages.success(request, f"Added as a task: {task.title}")
        elif action == "decline":
            daily_plan.set_item_status(item, DailyActionItem.Status.DECLINED)
            messages.success(request, "Suggestion declined.")
        else:
            messages.error(request, "Unknown action.")
    except TaskRuleError as exc:
        messages.error(request, str(exc))
    return redirect("business:daily_plan", pk=execution.pk)


@login_required
@require_feature("DAILY_ACTION_PLAN")
@require_POST
def preferences_update(request, pk):
    execution = _owned(request, pk)
    prefs = daily_plan.preferences_for(execution)
    form = PreferencesForm(request.POST)
    if not form.is_valid():
        messages.error(request, next(iter(form.errors.values()))[0])
        return redirect("business:daily_plan", pk=execution.pk)
    data = form.cleaned_data
    prefs.working_hours_per_day = data["working_hours_per_day"]
    prefs.working_days = "".join(sorted(data["working_days"]))
    prefs.timezone = data["timezone"]
    prefs.auto_generation_enabled = data["auto_generation_enabled"]
    prefs.generation_time = data["generation_time"]
    prefs.notify_when_ready = data["notify_when_ready"]
    prefs.save()
    messages.success(request, "Preferences saved.")
    return redirect("business:daily_plan", pk=execution.pk)
