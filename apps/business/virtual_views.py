"""AI virtual department pages: the department list, chat, approving recommended tasks, task reports.
Owner-only, behind the VIRTUAL_DEPARTMENTS flag."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_http_methods

from apps.core.flags import require_feature
from apps.core.seo import seo_context

from . import virtual_departments as service
from .models import BusinessExecution, DepartmentMessage, DepartmentWork, Task, VirtualDepartment
from .virtual_departments import DepartmentProblem


def _owned(request, pk):
    return get_object_or_404(BusinessExecution.objects.select_related("roadmap"), pk=pk, owner=request.user)


def _department(key):
    return get_object_or_404(VirtualDepartment, key=key, is_enabled=True)


def _chat_url(execution, department):
    return reverse("business:ai_department_chat", args=[execution.pk, department.key])


@login_required
@require_feature("VIRTUAL_DEPARTMENTS")
@require_http_methods(["GET"])
def departments_page(request, pk):
    execution = _owned(request, pk)
    context = {
        "execution": execution,
        "departments": VirtualDepartment.objects.filter(is_enabled=True),
        "recent_work": DepartmentWork.objects.filter(execution=execution).select_related("task", "department")[:5],
        **seo_context("AI departments", noindex=True),
    }
    return render(request, "business/ai_departments.html", context)


@login_required
@require_feature("VIRTUAL_DEPARTMENTS")
@require_http_methods(["GET"])
def department_chat(request, pk, key):
    execution = _owned(request, pk)
    department = _department(key)
    conversation = service.conversation_for(execution, department)
    context = {
        "execution": execution,
        "department": department,
        "chat_messages": conversation.messages.select_related("ai_job")[:60],
        "questions": department.suggested_questions or [],
        **seo_context(f"{department.name}: {execution.name}", noindex=True),
    }
    return render(request, "business/department_chat.html", context)


@login_required
@require_feature("VIRTUAL_DEPARTMENTS")
@require_POST
def department_message(request, pk, key):
    execution = _owned(request, pk)
    department = _department(key)
    conversation = service.conversation_for(execution, department)
    try:
        service.ask(conversation, request.POST.get("message", ""), actor=request.user)
    except DepartmentProblem as exc:
        messages.error(request, str(exc))
    return redirect(_chat_url(execution, department))


@login_required
@require_feature("VIRTUAL_DEPARTMENTS")
@require_POST
def department_approve(request, pk, key, message_pk, index):
    execution = _owned(request, pk)
    department = _department(key)
    message = get_object_or_404(DepartmentMessage, pk=message_pk, conversation__execution=execution,
                                conversation__department=department, role=DepartmentMessage.Role.ASSISTANT)
    try:
        task = service.approve_recommendation(message, index, request.user)
    except DepartmentProblem as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Task created: {task.title}")
    return redirect(_chat_url(execution, department))


@login_required
@require_feature("VIRTUAL_DEPARTMENTS")
@require_POST
def task_department_work(request, pk, task_pk):
    execution = _owned(request, pk)
    task = get_object_or_404(Task, pk=task_pk, execution=execution)
    department = _department(request.POST.get("department", ""))
    try:
        service.work_on_task(execution, task, department, request.POST.get("note", ""), request.user)
    except DepartmentProblem as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"{department.name} has written its report. Review it under Department reports.")
    return redirect("business:task_detail", pk=execution.pk, task_pk=task.pk)


@login_required
@require_feature("VIRTUAL_DEPARTMENTS")
@require_http_methods(["GET"])
def department_reports(request, pk):
    execution = _owned(request, pk)
    context = {
        "execution": execution,
        "works": DepartmentWork.objects.filter(execution=execution).select_related("task", "department")[:50],
        **seo_context("Department reports", noindex=True),
    }
    return render(request, "business/department_reports.html", context)
