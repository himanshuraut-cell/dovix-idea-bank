"""Business execution rules: when a workspace can start, how it is created once, and department management."""
from django.db import IntegrityError, transaction

from .models import (
    BusinessDepartment,
    BusinessExecution,
    BusinessSector,
    DepartmentTemplate,
    Roadmap,
)

STARTABLE_ROADMAP_STATUSES = (Roadmap.Status.COMPLETED, Roadmap.Status.PARTIAL)


class ExecutionError(Exception):
    """A rule prevented the action. The message is safe to show users."""


def can_start(roadmap):
    if roadmap.status not in STARTABLE_ROADMAP_STATUSES:
        raise ExecutionError("Finish generating the roadmap before starting business execution.")


def sector_for(roadmap):
    """The first sector on the roadmap that matches a sector record. Sectors may be stored as "A, B"."""
    names = [name.strip() for name in str((roadmap.inputs or {}).get("industry", "")).split(",") if name.strip()]
    for name in names:
        sector = BusinessSector.objects.filter(name=name).first()
        if sector:
            return sector
    return None


def applicable_templates(sector):
    return [t for t in DepartmentTemplate.objects.filter(is_active=True).prefetch_related("sectors")
            if t.applies_to(sector)]


def start_execution(roadmap, owner, business_start_date=None, target_launch_date=None):
    """Create the execution workspace for a roadmap. Returns (execution, created).

    Safe to call repeatedly: the roadmap row is locked, so a double click or two tabs cannot create two
    workspaces, and an existing workspace is returned unchanged.
    """
    with transaction.atomic():
        locked = Roadmap.objects.select_for_update().get(pk=roadmap.pk)
        existing = BusinessExecution.objects.filter(roadmap=locked).first()
        if existing is not None:
            return existing, False
        can_start(locked)
        if locked.owner_id != owner.pk:
            raise ExecutionError("Only the owner of this roadmap can start its business execution.")

        execution = BusinessExecution.objects.create(
            roadmap=locked,
            owner=owner,
            business_start_date=business_start_date,
            target_launch_date=target_launch_date,
        )
        sector = sector_for(locked)
        for template in applicable_templates(sector):
            BusinessDepartment.objects.create(
                execution=execution,
                template=template,
                name=template.name,
                description=template.description,
                icon_class=template.icon_class,
                objectives=template.default_objectives,
            )
    return execution, True


def _clean_name(name, execution, exclude_pk=None):
    name = (name or "").strip()
    if not name:
        raise ExecutionError("Enter a department name.")
    if len(name) > 120:
        raise ExecutionError("Keep the department name under 120 characters.")
    clashes = BusinessDepartment.objects.filter(execution=execution, name__iexact=name)
    if exclude_pk:
        clashes = clashes.exclude(pk=exclude_pk)
    if clashes.exists():
        raise ExecutionError("This business already has a department with that name.")
    return name


def add_department(execution, name, description="", icon_class="", objectives=""):
    name = _clean_name(name, execution)
    try:
        return BusinessDepartment.objects.create(
            execution=execution,
            name=name,
            description=description.strip(),
            icon_class=icon_class.strip() or "fa-solid fa-folder",
            objectives=objectives.strip(),
            is_custom=True,
        )
    except IntegrityError as exc:
        raise ExecutionError("This business already has a department with that name.") from exc


def update_department(department, name, description="", icon_class="", objectives=""):
    department.name = _clean_name(name, department.execution, exclude_pk=department.pk)
    department.description = description.strip()
    department.icon_class = icon_class.strip() or department.icon_class
    department.objectives = objectives.strip()
    department.save()
    return department


def set_department_status(department, archived):
    department.status = BusinessDepartment.Status.ARCHIVED if archived else BusinessDepartment.Status.ACTIVE
    department.save(update_fields=["status", "updated_at"])
    return department
