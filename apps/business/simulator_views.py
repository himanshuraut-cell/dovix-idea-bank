"""Financial simulator pages. Owner-only, behind the FINANCIAL_SIMULATOR flag."""
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_http_methods

from apps.core.flags import require_feature
from apps.core.seo import seo_context

from . import simulator_ai
from .models import BusinessExecution, FinancialScenario, ScenarioKind, ScenarioPreset
from .simulator import Multipliers, SimulationError, project, validate
from .simulator_forms import ASSUMPTION_FIELDS, SimulatorForm, assumptions_from_dict, assumptions_to_dict

MAX_COMPARE = 4


def _owned(request, pk):
    return get_object_or_404(BusinessExecution.objects.select_related("roadmap"), pk=pk, owner=request.user)


def _presets():
    return list(ScenarioPreset.objects.filter(is_active=True))


def _apply(base, preset):
    """The base assumptions under one scenario. Without a preset, the base is used unchanged."""
    m = preset.multipliers() if preset else Multipliers(customers=1, growth=1, price=1, cost=1)
    return base.scaled(m.customers, m.growth, m.price, m.cost)


def _run_all(base, presets):
    results = []
    for preset in presets:
        projection = project(_apply(base, preset))
        results.append({"kind": preset.kind, "label": preset.label, "summary": projection.summary,
                        "months": projection.months})
    return results


def _chart(results, view_kind):
    if not results:
        return {}
    labels = [row["month"] for row in results[0]["months"]]
    chosen = next((r for r in results if r["kind"] == view_kind), results[0])
    return {
        "labels": labels,
        "cumulative": [{"label": r["label"], "data": [float(row["cumulative_cash"]) for row in r["months"]]}
                       for r in results],
        "monthly": {
            "label": chosen["label"],
            "revenue": [float(row["revenue"]) for row in chosen["months"]],
            "expenses": [float(row["expenses"]) for row in chosen["months"]],
            "profit": [float(row["profit"]) for row in chosen["months"]],
        },
    }


@login_required
@require_feature("FINANCIAL_SIMULATOR")
@require_http_methods(["GET"])
def simulator_page(request, pk):
    execution = _owned(request, pk)
    presets = _presets()
    view_kind = request.GET.get("view", ScenarioKind.EXPECTED)
    context = {
        "execution": execution,
        "results": None,
        "chart": None,
        "view_kind": view_kind,
        "kinds": ScenarioKind.choices,
        "scenarios": FinancialScenario.objects.filter(execution=execution).select_related("execution"),
        **seo_context(f"Financial simulator: {execution.name}", noindex=True),
    }
    if any(name in request.GET for name in ASSUMPTION_FIELDS):
        form = SimulatorForm(request.GET)
        if form.is_valid():
            try:
                base = form.to_assumptions()
                results = _run_all(base, presets)
            except SimulationError as exc:
                messages.error(request, str(exc))
            else:
                context.update({"results": results, "chart": _chart(results, view_kind), "base": base,
                                "assumptions": assumptions_to_dict(base),
                                "query": urlencode(form.cleaned_data),
                                "view_months": next((r["months"] for r in results if r["kind"] == view_kind),
                                                    results[0]["months"])})
        else:
            first = next(iter(form.errors.values()))[0]
            messages.error(request, first)
        context["form"] = form
    else:
        context["form"] = SimulatorForm()
    if not presets:
        messages.error(request, "No scenario presets are set up. Run seed_phase3_defaults, or add presets in Django Admin.")
    return render(request, "business/simulator.html", context)


@login_required
@require_feature("FINANCIAL_SIMULATOR")
@require_POST
def scenario_save(request, pk):
    execution = _owned(request, pk)
    form = SimulatorForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Check the assumptions before saving.")
        return redirect("business:simulator", pk=execution.pk)
    base = form.to_assumptions()
    try:
        validate(base)
    except SimulationError as exc:
        messages.error(request, str(exc))
        return redirect("business:simulator", pk=execution.pk)
    kind = request.POST.get("kind", ScenarioKind.EXPECTED)
    if kind not in ScenarioKind.values:
        kind = ScenarioKind.EXPECTED
    name = " ".join(request.POST.get("name", "").split())[:120] or "Untitled scenario"
    scenario = FinancialScenario.objects.create(execution=execution, name=name, kind=kind,
                                                inputs=assumptions_to_dict(base), created_by=request.user)
    messages.success(request, "Scenario saved.")
    return redirect("business:scenario_detail", pk=execution.pk, scenario_pk=scenario.pk)


@login_required
@require_feature("FINANCIAL_SIMULATOR")
@require_http_methods(["GET"])
def scenario_detail(request, pk, scenario_pk):
    execution = _owned(request, pk)
    scenario = get_object_or_404(FinancialScenario, pk=scenario_pk, execution=execution)
    preset = ScenarioPreset.objects.filter(kind=scenario.kind).first()
    base = assumptions_from_dict(scenario.inputs)
    try:
        projection = project(_apply(base, preset))
    except SimulationError as exc:
        messages.error(request, str(exc))
        return redirect("business:simulator", pk=execution.pk)
    results = [{"kind": scenario.kind, "label": preset.label if preset else scenario.get_kind_display(),
                "summary": projection.summary, "months": projection.months}]
    context = {
        "execution": execution,
        "scenario": scenario,
        "base": base,
        "summary": projection.summary,
        "months": projection.months,
        "chart": _chart(results, scenario.kind),
        "preset_label": results[0]["label"],
        **seo_context(scenario.name, noindex=True),
    }
    return render(request, "business/scenario_detail.html", context)


@login_required
@require_feature("FINANCIAL_SIMULATOR")
@require_POST
def scenario_recommend(request, pk, scenario_pk):
    execution = _owned(request, pk)
    scenario = get_object_or_404(FinancialScenario, pk=scenario_pk, execution=execution)
    preset = ScenarioPreset.objects.filter(kind=scenario.kind).first()
    label = preset.label if preset else scenario.get_kind_display()
    recommendations, error = simulator_ai.recommend(scenario, label, _apply(assumptions_from_dict(scenario.inputs), preset))
    if error:
        messages.error(request, error)
    elif recommendations:
        messages.success(request, "Recommendations updated.")
    else:
        messages.info(request, "The AI returned no recommendations for this scenario.")
    return redirect("business:scenario_detail", pk=execution.pk, scenario_pk=scenario.pk)


@login_required
@require_feature("FINANCIAL_SIMULATOR")
@require_POST
def scenario_delete(request, pk, scenario_pk):
    execution = _owned(request, pk)
    scenario = get_object_or_404(FinancialScenario, pk=scenario_pk, execution=execution)
    scenario.delete()
    messages.success(request, "Scenario deleted.")
    return redirect("business:simulator", pk=execution.pk)


@login_required
@require_feature("FINANCIAL_SIMULATOR")
@require_http_methods(["GET"])
def scenario_compare(request, pk):
    execution = _owned(request, pk)
    ids = [int(raw) for raw in request.GET.getlist("scenario") if raw.isdigit()][:MAX_COMPARE]
    scenarios = list(FinancialScenario.objects.filter(execution=execution, pk__in=ids))
    presets = {p.kind: p for p in ScenarioPreset.objects.all()}
    rows = []
    for scenario in scenarios:
        preset = presets.get(scenario.kind)
        projection = project(_apply(assumptions_from_dict(scenario.inputs), preset))
        rows.append({"scenario": scenario, "summary": projection.summary, "months": projection.months,
                     "kind_label": preset.label if preset else scenario.get_kind_display()})
    longest = max((len(r["months"]) for r in rows), default=0)
    chart = {
        "labels": list(range(1, longest + 1)),
        "series": [{"label": f"{r['scenario'].name} ({r['kind_label']})",
                    "data": [float(m["cumulative_cash"]) for m in r["months"]] + [None] * (longest - len(r["months"]))}
                   for r in rows],
    }
    context = {
        "execution": execution,
        "rows": rows,
        "chart": chart,
        "too_few": len(rows) < 2,
        **seo_context("Compare scenarios", noindex=True),
    }
    return render(request, "business/scenario_compare.html", context)
