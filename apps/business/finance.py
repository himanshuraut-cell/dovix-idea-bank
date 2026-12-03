"""Deterministic financial projections for Roadmap Phase 2.

The AI supplies the assumptions (price, costs, volumes). This module does the arithmetic, so the
numbers are reproducible and can be checked. Results are estimates from the stated assumptions,
not forecasts.
"""
import math
from decimal import Decimal, InvalidOperation

SCENARIOS = ("conservative", "expected", "optimistic")
METHOD_NOTE = ("Calculated from the assumptions below using simple unit economics. Not a forecast. "
               "Change an assumption and the results change accordingly.")


def _money(value):
    return float(Decimal(value).quantize(Decimal("0.01")))


def _months(value):
    return float(Decimal(value).quantize(Decimal("0.1")))


def _number(value, name):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number") from exc
    if number < 0:
        raise ValueError(f"{name} cannot be negative")
    return number


def project(model):
    """Return break-even and scenario projections for the financial_model block.

    Returns {"error": "..."} when the assumptions are missing or cannot give a result.
    """
    if not isinstance(model, dict):
        return {"error": "The financial assumptions were not provided."}
    try:
        price = _number(model["price_per_unit"], "Price per unit")
        variable = _number(model["variable_cost_per_unit"], "Variable cost per unit")
        fixed = _number(model["fixed_monthly_costs"], "Fixed monthly costs")
        investment = _number(model["initial_investment"], "Initial investment")
        volumes = model["units_per_month"]
        units = {name: _number(volumes[name], f"Units per month ({name})") for name in SCENARIOS}
    except (KeyError, TypeError, ValueError) as exc:
        return {"error": str(exc) if isinstance(exc, ValueError) else "Some financial assumptions are missing."}

    contribution = price - variable
    if contribution <= 0:
        return {"error": "The price per unit must be higher than the variable cost per unit to break even.",
                "assumptions": _assumptions(price, variable, fixed, investment, units)}

    break_even_units = math.ceil(fixed / contribution) if fixed else 0
    scenarios = {}
    for name in SCENARIOS:
        monthly_revenue = units[name] * price
        monthly_profit = units[name] * contribution - fixed
        scenarios[name] = {
            "units_per_month": int(units[name]),
            "monthly_revenue": _money(monthly_revenue),
            "monthly_profit": _money(monthly_profit),
            "annual_revenue": _money(monthly_revenue * 12),
            "annual_profit": _money(monthly_profit * 12),
            "payback_months": (_months(investment / monthly_profit)
                               if monthly_profit > 0 and investment > 0 else None),
            "meets_break_even": units[name] >= break_even_units,
        }

    return {
        "break_even_units_per_month": break_even_units,
        "break_even_revenue_per_month": _money(break_even_units * price),
        "contribution_per_unit": _money(contribution),
        "scenarios": scenarios,
        "assumptions": _assumptions(price, variable, fixed, investment, units),
        "method": METHOD_NOTE,
    }


def _assumptions(price, variable, fixed, investment, units):
    return {
        "price_per_unit": float(price),
        "variable_cost_per_unit": float(variable),
        "fixed_monthly_costs": float(fixed),
        "initial_investment": float(investment),
        "units_per_month": {name: float(value) for name, value in units.items()},
    }
