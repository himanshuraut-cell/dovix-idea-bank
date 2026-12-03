from datetime import date

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_http_methods

from apps.core.flags import require_feature
from apps.core.seo import seo_context

from .execution_dashboard import money
from .models import BusinessExecution, FinancialCategory, FinancialTransaction, TaskActivity

INPUT = {"class": "form-input"}
KIND_TO_CATEGORY = {
    FinancialTransaction.Kind.INITIAL_INVESTMENT: FinancialCategory.Kind.INVESTMENT,
    FinancialTransaction.Kind.ADDITIONAL_INVESTMENT: FinancialCategory.Kind.INVESTMENT,
    FinancialTransaction.Kind.EXPENSE: FinancialCategory.Kind.EXPENSE,
    FinancialTransaction.Kind.REVENUE: FinancialCategory.Kind.REVENUE,
}


class CategorySelect(forms.Select):
    """Category dropdown that tags each option with its category kind, so the page can show only matching ones."""

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex=subindex, attrs=attrs)
        instance = getattr(value, "instance", None)
        if instance is not None:
            option["attrs"]["data-kind"] = instance.kind
        return option


class FinanceForm(forms.Form):
    kind = forms.ChoiceField(label="Type", choices=FinancialTransaction.Kind.choices, widget=forms.Select(attrs=INPUT))
    category = forms.ModelChoiceField(label="Category", queryset=FinancialCategory.objects.filter(is_active=True),
                                      widget=CategorySelect(attrs=INPUT))
    amount = forms.DecimalField(label="Amount", min_value=0.01, max_digits=14, decimal_places=2,
                                widget=forms.NumberInput(attrs={**INPUT, "step": "0.01"}))
    transaction_date = forms.DateField(label="Date", initial=date.today,
                                       widget=forms.DateInput(attrs={**INPUT, "type": "date"}))
    description = forms.CharField(label="Description", required=False, max_length=300,
                                  widget=forms.TextInput(attrs=INPUT))

    def clean(self):
        cleaned = super().clean()
        kind, category = cleaned.get("kind"), cleaned.get("category")
        if kind and category and category.kind != KIND_TO_CATEGORY.get(kind):
            self.add_error("category", "Choose a category that matches the type.")
        if cleaned.get("transaction_date") and cleaned["transaction_date"] > date.today():
            self.add_error("transaction_date", "The date cannot be in the future.")
        return cleaned


def _owned(request, pk):
    return get_object_or_404(BusinessExecution.objects.select_related("roadmap"), pk=pk, owner=request.user)


@login_required
@require_feature("BASIC_FINANCIAL_TRACKING")
@require_http_methods(["GET"])
def finance_page(request, pk):
    execution = _owned(request, pk)
    # Quick-action links open the form with the matching type already chosen.
    preset = {"investment": FinancialTransaction.Kind.INITIAL_INVESTMENT, "revenue": FinancialTransaction.Kind.REVENUE}
    kind = preset.get(request.GET.get("kind", ""), FinancialTransaction.Kind.EXPENSE)
    form = FinanceForm(initial={"kind": kind, "transaction_date": date.today()})
    context = {
        "execution": execution,
        "form": form,
        "money": money(execution, date.today()),
        "transactions": FinancialTransaction.objects.filter(execution=execution).select_related("category").prefetch_related("attachments")[:100],
        **seo_context(f"Finances: {execution.name}", noindex=True),
    }
    return render(request, "business/finance.html", context)


@login_required
@require_feature("BASIC_FINANCIAL_TRACKING")
@require_POST
def finance_add(request, pk):
    execution = _owned(request, pk)
    form = FinanceForm(request.POST)
    if not form.is_valid():
        first = next(iter(form.errors.values()))[0]
        messages.error(request, first)
        return redirect("business:finance", pk=execution.pk)
    data = form.cleaned_data
    record = FinancialTransaction.objects.create(
        execution=execution,
        kind=data["kind"],
        category=data["category"],
        amount=data["amount"],
        currency=execution.currency,
        description=data.get("description", "").strip(),
        transaction_date=data["transaction_date"],
        recorded_by=request.user,
    )
    TaskActivity.objects.create(execution=execution, actor=request.user, action="financial_recorded",
                                detail=f"{record.get_kind_display()}: {record.amount} {record.currency}"[:400])
    messages.success(request, "Recorded.")
    return redirect("business:finance", pk=execution.pk)


@login_required
@require_feature("BASIC_FINANCIAL_TRACKING")
@require_POST
def finance_delete(request, pk, transaction_pk):
    execution = _owned(request, pk)
    try:
        record = FinancialTransaction.objects.get(pk=transaction_pk, execution=execution)
    except FinancialTransaction.DoesNotExist as exc:
        raise Http404 from exc
    detail = f"Removed {record.get_kind_display()}: {record.amount} {record.currency}"
    record.delete()
    TaskActivity.objects.create(execution=execution, actor=request.user, action="financial_removed", detail=detail)
    messages.success(request, "Record removed.")
    return redirect("business:finance", pk=execution.pk)
