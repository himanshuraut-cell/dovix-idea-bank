"""Business notifications: one place that knows what each event says and where it links."""
from apps.core.notifications import notify


def _owner(execution):
    return execution.owner


def plan_ready(plan, email=False):
    execution = plan.execution
    notify(_owner(execution), "plan_ready", "Today's plan is ready",
           body=f"{execution.name}: {plan.focus[:200]}",
           link=f"/execution/{execution.pk}/plan/", dedupe_key=f"plan_ready:{plan.pk}", email=email)


def plan_failed(plan):
    execution = plan.execution
    notify(_owner(execution), "ai_failed", "Today's plan could not be created",
           body=plan.error_message[:300], link=f"/execution/{execution.pk}/plan/",
           dedupe_key=f"plan_failed:{plan.pk}")


def audit_done(audit):
    execution = audit.execution
    notify(_owner(execution), "audit_done", "Risk check completed",
           body=f"{audit.new_count} new, {audit.updated_count} updated, {audit.reopened_count} reopened.",
           link=f"/execution/{execution.pk}/audit/", dedupe_key=f"audit_done:{audit.pk}")


def audit_failed(audit):
    execution = audit.execution
    notify(_owner(execution), "ai_failed", "Risk check could not be completed",
           body=audit.error_message[:300], link=f"/execution/{execution.pk}/audit/",
           dedupe_key=f"audit_failed:{audit.pk}")


def critical_gap(gap):
    execution = gap.execution
    notify(_owner(execution), "critical_gap", "Critical gap identified",
           body=gap.title[:300], link=f"/execution/{execution.pk}/gaps/{gap.pk}/",
           dedupe_key=f"critical_gap:{gap.pk}")


def task_unblocked(task):
    execution = task.execution
    notify(_owner(execution), "dependency_resolved", "A task is ready to start",
           body=f"{task.title} is no longer waiting for anything.",
           link=f"/execution/{execution.pk}/tasks/{task.pk}/",
           dedupe_key=f"unblocked:{task.pk}:{task.version}")


def phase_completed(execution, number, phase_name):
    notify(_owner(execution), "phase_completed", f"Phase {number} completed",
           body=f"{phase_name} is finished for {execution.name}.",
           link=f"/execution/{execution.pk}/", dedupe_key=f"phase_done:{execution.pk}:{number}")


def generation_failed(execution, what, message, dedupe):
    notify(_owner(execution), "ai_failed", f"{what} failed", body=message[:300],
           link=f"/execution/{execution.pk}/", dedupe_key=dedupe)


def due_soon(task, today):
    execution = task.execution
    label = "overdue" if task.due_date < today else "due soon"
    notify(_owner(execution), "deadline", f"Task {label}: {task.title}"[:200],
           body=f"Due {task.due_date:%d %b %Y}.",
           link=f"/execution/{execution.pk}/tasks/{task.pk}/",
           dedupe_key=f"due:{task.pk}:{today.isoformat()}")


def competitor_changed(competitor, snapshot, details):
    execution = competitor.execution
    notify(_owner(execution), "competitor_change", f"{competitor.name}: significant change",
           body=details[0][:300], link=f"/execution/{execution.pk}/competitors/{competitor.pk}/",
           dedupe_key=f"competitor_change:{snapshot.pk}")
