from django import forms

from .models import BudgetRange, BusinessSector, BusinessType, Country
from .validation_forms import initial_from_names

INPUT = {"class": "form-input"}


class RoadmapForm(forms.Form):
    business_name = forms.CharField(
        label="Business name or idea", max_length=120, required=False,
        widget=forms.TextInput(attrs={**INPUT, "placeholder": "For example: Neighbourhood Tutor Connect"}),
    )
    business_description = forms.CharField(
        label="Describe the business", max_length=2000, required=False,
        widget=forms.Textarea(attrs={**INPUT, "rows": 4,
                                     "placeholder": "What you will offer, to whom, and how it will work"}),
    )
    industry = forms.ModelChoiceField(
        queryset=BusinessSector.objects.filter(is_active=True), label="Industry",
        required=False, empty_label="Choose a sector", widget=forms.Select(attrs=INPUT),
    )
    country = forms.ModelChoiceField(
        queryset=Country.objects.filter(is_active=True), label="Country",
        required=False, empty_label="Choose a country", widget=forms.Select(attrs=INPUT),
    )
    budget = forms.ModelChoiceField(
        queryset=BudgetRange.objects.filter(is_active=True), label="Available budget",
        required=False, empty_label="Choose a budget", widget=forms.Select(attrs=INPUT),
    )
    target_audience = forms.CharField(
        label="Target audience", max_length=500, required=False,
        widget=forms.TextInput(attrs={**INPUT, "placeholder": "For example: parents of students in grades 6 to 10"}),
    )
    business_type = forms.ModelChoiceField(
        queryset=BusinessType.objects.filter(is_active=True), label="Business model",
        required=False, empty_label="Choose online, offline or hybrid", widget=forms.Select(attrs=INPUT),
    )
    launch_timeline = forms.CharField(
        label="Expected launch timeline", max_length=100, required=False,
        widget=forms.TextInput(attrs={**INPUT, "placeholder": "For example: 6 months"}),
    )
    skills = forms.CharField(
        label="Technical experience and skills", max_length=500, required=False,
        widget=forms.TextInput(attrs={**INPUT, "placeholder": "For example: basic web development, accounting"}),
    )

    # Advanced options (optional)
    state = forms.CharField(label="State", max_length=100, required=False, widget=forms.TextInput(attrs=INPUT))
    city = forms.CharField(label="City", max_length=100, required=False, widget=forms.TextInput(attrs=INPUT))
    team_size = forms.CharField(label="Team size", max_length=100, required=False,
                                widget=forms.TextInput(attrs={**INPUT, "placeholder": "For example: 2 founders"}))
    additional_requirements = forms.CharField(
        label="Additional requirements", max_length=1000, required=False,
        widget=forms.Textarea(attrs={**INPUT, "rows": 3}),
    )

    ADVANCED_FIELDS = ["state", "city", "team_size", "additional_requirements"]

    def to_inputs(self):
        data = self.cleaned_data
        return {
            "business_name": data.get("business_name", ""),
            "business_description": data.get("business_description", ""),
            "industry": data["industry"].name if data.get("industry") else "",
            "country": data["country"].name if data.get("country") else "",
            "state": data.get("state", ""),
            "city": data.get("city", ""),
            "budget": data["budget"].name if data.get("budget") else "",
            "target_audience": data.get("target_audience", ""),
            "business_type": data["business_type"].name if data.get("business_type") else "",
            "team_size": data.get("team_size", ""),
            "launch_timeline": data.get("launch_timeline", ""),
            "skills": data.get("skills", ""),
            "additional_requirements": data.get("additional_requirements", ""),
        }


def initial_from_handoff(handoff):
    initial = initial_from_names(handoff)
    initial.pop("target_customers", None)
    initial["target_audience"] = handoff.get("target_audience", "")
    initial["launch_timeline"] = handoff.get("launch_timeline", "")
    initial["skills"] = handoff.get("skills", "")
    return initial
