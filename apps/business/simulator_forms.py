"""Form and conversion helpers for the financial simulator."""
from django import forms

from .simulator import HORIZONS, Assumptions

INPUT = {"class": "form-input"}
ASSUMPTION_FIELDS = ("investment", "price", "customers", "monthly_growth_pct", "variable_cost", "fixed_expenses",
                     "horizon_months")


class SimulatorForm(forms.Form):
    investment = forms.DecimalField(label="Investment (one-time, money you put in)", min_value=0,
                                    max_digits=14, decimal_places=2,
                                    widget=forms.NumberInput(attrs={**INPUT, "step": "0.01"}))
    price = forms.DecimalField(label="Selling price per unit", min_value=0, max_digits=14, decimal_places=2,
                               widget=forms.NumberInput(attrs={**INPUT, "step": "0.01"}))
    customers = forms.DecimalField(label="Customers (units) in month 1", min_value=0, max_digits=12,
                                   decimal_places=2, widget=forms.NumberInput(attrs={**INPUT, "step": "0.01"}))
    monthly_growth_pct = forms.DecimalField(label="Customer growth each month (%)", min_value=-50, max_value=100,
                                            max_digits=6, decimal_places=2,
                                            widget=forms.NumberInput(attrs={**INPUT, "step": "0.01"}))
    variable_cost = forms.DecimalField(label="Variable cost per unit (materials, delivery, fees)", min_value=0,
                                       max_digits=14, decimal_places=2,
                                       widget=forms.NumberInput(attrs={**INPUT, "step": "0.01"}))
    fixed_expenses = forms.DecimalField(label="Fixed expenses per month (rent, salaries, tools)", min_value=0,
                                        max_digits=14, decimal_places=2,
                                        widget=forms.NumberInput(attrs={**INPUT, "step": "0.01"}))
    horizon_months = forms.TypedChoiceField(label="Projection length", choices=[(h, f"{h} months") for h in HORIZONS],
                                            coerce=int, initial=36, widget=forms.Select(attrs=INPUT))

    def to_assumptions(self):
        data = self.cleaned_data
        return Assumptions(
            investment=data["investment"], price=data["price"], customers=data["customers"],
            monthly_growth_pct=data["monthly_growth_pct"], variable_cost=data["variable_cost"],
            fixed_expenses=data["fixed_expenses"], horizon_months=data["horizon_months"],
        )


def assumptions_to_dict(a):
    return {
        "investment": str(a.investment), "price": str(a.price), "customers": str(a.customers),
        "monthly_growth_pct": str(a.monthly_growth_pct), "variable_cost": str(a.variable_cost),
        "fixed_expenses": str(a.fixed_expenses), "horizon_months": a.horizon_months,
    }


def assumptions_from_dict(data):
    from decimal import Decimal

    return Assumptions(
        investment=Decimal(data["investment"]), price=Decimal(data["price"]),
        customers=Decimal(data["customers"]), monthly_growth_pct=Decimal(data["monthly_growth_pct"]),
        variable_cost=Decimal(data["variable_cost"]), fixed_expenses=Decimal(data["fixed_expenses"]),
        horizon_months=int(data["horizon_months"]),
    )
