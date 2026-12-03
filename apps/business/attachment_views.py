"""Upload, download and remove files attached to tasks and financial records. Owner-only."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST, require_http_methods

from apps.core.flags import require_feature

from .attachments import AttachmentError, validate_attachment
from .models import BusinessExecution, FinancialTransaction, Task, TaskActivity, TaskAttachment, TransactionAttachment


def _owned(request, pk):
    return get_object_or_404(BusinessExecution, pk=pk, owner=request.user)


def _attach(request, parent, attachment_model, parent_field):
    upload = request.FILES.get("file")
    if upload is None:
        raise AttachmentError("Choose a file to attach.")
    existing = attachment_model.objects.filter(**{parent_field: parent}).count()
    name = validate_attachment(upload, existing)
    record = attachment_model(**{parent_field: parent}, original_name=name, size_bytes=upload.size,
                              uploaded_by=request.user)
    record.file.save(name, upload, save=True)
    return record


def _download(attachment, inline=False):
    try:
        handle = attachment.file.open("rb")
    except FileNotFoundError as exc:
        raise Http404 from exc
    response = FileResponse(handle, as_attachment=not inline, filename=attachment.original_name)
    response["X-Content-Type-Options"] = "nosniff"
    return response


@login_required
@require_feature("TASK_MANAGEMENT")
@require_POST
def task_attachment_upload(request, pk, task_pk):
    execution = _owned(request, pk)
    task = get_object_or_404(Task, pk=task_pk, execution=execution)
    try:
        record = _attach(request, task, TaskAttachment, "task")
    except AttachmentError as exc:
        messages.error(request, str(exc))
    else:
        TaskActivity.objects.create(execution=execution, actor=request.user, task=task,
                                    action="attachment_added", detail=record.original_name[:400])
        messages.success(request, "File attached.")
    return redirect("business:task_detail", pk=execution.pk, task_pk=task.pk)


@login_required
@require_feature("TASK_MANAGEMENT")
@require_http_methods(["GET"])
def task_attachment_download(request, pk, task_pk, attachment_pk):
    execution = _owned(request, pk)
    attachment = get_object_or_404(TaskAttachment, pk=attachment_pk, task_id=task_pk, task__execution=execution)
    return _download(attachment, inline=request.GET.get("inline") == "1")


@login_required
@require_feature("TASK_MANAGEMENT")
@require_POST
def task_attachment_delete(request, pk, task_pk, attachment_pk):
    execution = _owned(request, pk)
    attachment = get_object_or_404(TaskAttachment, pk=attachment_pk, task_id=task_pk, task__execution=execution)
    task, name = attachment.task, attachment.original_name
    attachment.delete()  # the post-delete signal removes the stored file
    TaskActivity.objects.create(execution=execution, actor=request.user, task=task,
                                action="attachment_removed", detail=name[:400])
    messages.success(request, "File removed.")
    return redirect("business:task_detail", pk=execution.pk, task_pk=task.pk)


@login_required
@require_feature("BASIC_FINANCIAL_TRACKING")
@require_POST
def finance_attachment_upload(request, pk, transaction_pk):
    execution = _owned(request, pk)
    record_tx = get_object_or_404(FinancialTransaction, pk=transaction_pk, execution=execution)
    try:
        record = _attach(request, record_tx, TransactionAttachment, "transaction")
    except AttachmentError as exc:
        messages.error(request, str(exc))
    else:
        TaskActivity.objects.create(execution=execution, actor=request.user, action="financial_attachment_added",
                                    detail=record.original_name[:400])
        messages.success(request, "File attached.")
    return redirect("business:finance", pk=execution.pk)


@login_required
@require_feature("BASIC_FINANCIAL_TRACKING")
@require_http_methods(["GET"])
def finance_attachment_download(request, pk, transaction_pk, attachment_pk):
    execution = _owned(request, pk)
    attachment = get_object_or_404(TransactionAttachment, pk=attachment_pk, transaction_id=transaction_pk,
                                   transaction__execution=execution)
    return _download(attachment)


@login_required
@require_feature("BASIC_FINANCIAL_TRACKING")
@require_POST
def finance_attachment_delete(request, pk, transaction_pk, attachment_pk):
    execution = _owned(request, pk)
    attachment = get_object_or_404(TransactionAttachment, pk=attachment_pk, transaction_id=transaction_pk,
                                   transaction__execution=execution)
    name = attachment.original_name
    attachment.delete()
    TaskActivity.objects.create(execution=execution, actor=request.user, action="financial_attachment_removed",
                                detail=name[:400])
    messages.success(request, "File removed.")
    return redirect("business:finance", pk=execution.pk)
