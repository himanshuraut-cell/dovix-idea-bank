"""Financial simulator: monthly projections with exact Decimal arithmetic. No database access.

Definitions
- Customers in month m = customers in month 1 * (1 + monthly growth) ** (m - 1). Growth is compound.
- Revenue = customers * price. Variable expenses = customers * variable cost.
- Expenses = fixed expenses + variable expenses. Profit = revenue - expenses.
- Cumulative cash = -investment + running total of profit (no tax, no working capital, no loans).
- Break-even month: first month in which profit is zero or more.
- Payback month: first month in which cumulative cash is zero or more (investment recovered).
- ROI: net profit over the horizon divided by the investment, as a percentage. Shown only when investment > 0.
- Break-even customers: fixed expenses / (price - variable cost) per month. Shown only when the price covers variable cost.
"""
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

HORIZONS = (12, 24, 36, 48, 60)
MIN_GROWTH_PCT = Decimal("-50")
MAX_GROWTH_PCT = Decimal("100")
HUNDRED = Decimal("100")
ZERO = Decimal("0")
CENT = Decimal("0.01")
ONE_DECIMAL = Decimal("0.1")


class SimulationError(ValueError):
    """Raised when the assumptions cannot produce a meaningful projection. The message is safe to show."""


@dataclass(frozen=True)
class Assumptions:
    investment: Decimal
    price: Decimal
    customers: Decimal
    monthly_growth_pct: Decimal
    variable_cost: Decimal
    fixed_expenses: Decimal
    horizon_months: int = 36

    def scaled(self, customers, growth, price, cost):
        """The same business under a scenario: each base assumption multiplied by a preset factor."""
        return Assumptions(
            investment=self.investment,
            price=self.price * price,
            customers=self.customers * customers,
            monthly_growth_pct=self.monthly_growth_pct * growth,
            variable_cost=self.variable_cost * cost,
            fixed_expenses=self.fixed_expenses,
            horizon_months=self.horizon_months,
        )


@dataclass(frozen=True)
class Multipliers:
    customers: Decimal
    growth: Decimal
    price: Decimal
    cost: Decimal


def validate(a):
    if a.investment < 0:
        raise SimulationError("Investment cannot be negative.")
    if a.price <= 0:
        raise SimulationError("The selling price must be more than zero.")
    if a.customers < 0:
        raise SimulationError("Customers cannot be negative.")
    if a.variable_cost < 0 or a.fixed_expenses < 0:
        raise SimulationError("Costs cannot be negative.")
    if not MIN_GROWTH_PCT <= a.monthly_growth_pct <= MAX_GROWTH_PCT:
        raise SimulationError("Monthly growth must be between -50% and 100%.")
    if a.horizon_months not in HORIZONS:
        raise SimulationError("Choose a horizon of 12, 24, 36, 48 or 60 months.")


def _money(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _one_decimal(value):
    return value.quantize(ONE_DECIMAL, rounding=ROUND_HALF_UP)


@dataclass
class Projection:
    months: list = field(default_factory=list)
    summary: dict = field(default_factory=dict)


def project(a):
    """Monthly projection and summary for one set of assumptions."""
    validate(a)
    rate = a.monthly_growth_pct / HUNDRED
    cumulative = -a.investment
    lowest = cumulative
    total_revenue = ZERO
    total_expenses = ZERO
    break_even_month = None
    payback_month = None
    rows = []

    for month in range(1, a.horizon_months + 1):
        customers = a.customers * (1 + rate) ** (month - 1)
        revenue = customers * a.price
        variable = customers * a.variable_cost
        expenses = a.fixed_expenses + variable
        profit = revenue - expenses
        cumulative += profit
        total_revenue += revenue
        total_expenses += expenses
        if break_even_month is None and profit >= 0:
            break_even_month = month
        if payback_month is None and cumulative >= 0:
            payback_month = month
        lowest = min(lowest, cumulative)
        rows.append({
            "month": month,
            "customers": _one_decimal(customers),
            "revenue": _money(revenue),
            "expenses": _money(expenses),
            "profit": _money(profit),
            "cumulative_cash": _money(cumulative),
        })

    net_profit = total_revenue - total_expenses
    margin = a.price - a.variable_cost
    warnings = []
    if margin <= 0:
        warnings.append("The selling price does not cover the variable cost, so every sale loses money.")
    if break_even_month is None:
        warnings.append("The business does not reach monthly break-even within the horizon.")
    if payback_month is None:
        warnings.append("The investment is not recovered within the horizon.")

    summary = {
        "total_revenue": _money(total_revenue),
        "total_expenses": _money(total_expenses),
        "net_profit": _money(net_profit),
        "unit_margin": _money(margin),
        "break_even_customers": _one_decimal(a.fixed_expenses / margin) if margin > 0 else None,
        "break_even_month": break_even_month,
        "payback_month": payback_month,
        "roi_pct": _one_decimal(net_profit / a.investment * HUNDRED) if a.investment > 0 else None,
        "lowest_cash": _money(lowest),
        "final_cash": _money(cumulative),
        "warnings": warnings,
    }
    return Projection(months=rows, summary=summary)


def scenario_projections(base, multipliers_by_kind):
    """Project the base assumptions under each scenario. Keys keep the order given."""
    results = {}
    for kind, m in multipliers_by_kind.items():
        results[kind] = project(base.scaled(m.customers, m.growth, m.price, m.cost))
    return results
