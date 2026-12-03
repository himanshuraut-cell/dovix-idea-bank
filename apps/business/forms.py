from django import forms

from apps.core.models import PlatformSettings

from .models import BudgetRange, BusinessSector, BusinessType, Country, ExperienceLevel

INPUT = {"class": "form-input"}

CUSTOMER_TYPES = [
    ("", "Not sure / not specified"),
    ("B2B", "Businesses (B2B)"),
    ("B2C", "Consumers (B2C)"),
    ("Both", "Both businesses and consumers"),
]
TEAM_TYPES = [
    ("", "Not specified"),
    ("Individual", "Individual (solo founder)"),
    ("Team", "Team-based business"),
]
CUSTOMER_LABELS = dict(CUSTOMER_TYPES)


class DiscoveryForm(forms.Form):
    # Simple section
    industry = forms.ModelChoiceField(
        queryset=BusinessSector.objects.filter(is_active=True), label="Industry or sector",
        empty_label="Choose a sector", widget=forms.Select(attrs=INPUT),
    )
    country = forms.ModelChoiceField(
        queryset=Country.objects.filter(is_active=True), label="Country",
        empty_label="Choose a country", widget=forms.Select(attrs=INPUT),
    )
    budget = forms.ModelChoiceField(
        queryset=BudgetRange.objects.filter(is_active=True), label="Available investment budget",
        empty_label="Choose a budget", widget=forms.Select(attrs=INPUT),
    )
    skills = forms.CharField(
        label="Your skills", max_length=500, min_length=2,
        widget=forms.TextInput(attrs={**INPUT, "placeholder": "For example: teaching, accounting, web design"}),
    )
    interests = forms.CharField(
        label="Your interests", max_length=500, required=False,
        widget=forms.TextInput(attrs={**INPUT, "placeholder": "For example: sustainability, food, technology"}),
    )
    experience = forms.ModelChoiceField(
        queryset=ExperienceLevel.objects.filter(is_active=True), label="Experience level",
        empty_label="Choose your experience", widget=forms.Select(attrs=INPUT),
    )
    business_type = forms.ModelChoiceField(
        queryset=BusinessType.objects.filter(is_active=True), label="Business type",
        empty_label="Choose online, offline or hybrid", widget=forms.Select(attrs=INPUT),
    )

    # Advanced options (optional)
    state = forms.CharField(label="State", max_length=100, required=False, widget=forms.TextInput(attrs=INPUT))
    city = forms.CharField(label="City", max_length=100, required=False, widget=forms.TextInput(attrs=INPUT))
    customer_type = forms.ChoiceField(
        label="Customer type", choices=CUSTOMER_TYPES, required=False, widget=forms.Select(attrs=INPUT)
    )
    team_type = forms.ChoiceField(
        label="Individual or team", choices=TEAM_TYPES, required=False, widget=forms.Select(attrs=INPUT)
    )
    additional_requirements = forms.CharField(
        label="Additional requirements", max_length=1000, required=False,
        widget=forms.Textarea(attrs={**INPUT, "rows": 3,
                                     "placeholder": "For example: no physical premises, must use local language"}),
    )

    ADVANCED_FIELDS = ["state", "city", "customer_type", "team_type", "additional_requirements"]

    def to_variables(self):
        """Map the cleaned form to the placeholder values used by the discovery prompt."""
        data = self.cleaned_data
        customer = CUSTOMER_LABELS.get(data.get("customer_type") or "", "")
        team = dict(TEAM_TYPES).get(data.get("team_type") or "", "")
        return {
            "idea_count": str(PlatformSettings.load().discovery_idea_count),
            "industry": data["industry"].name,
            "country": data["country"].name,
            "state": data.get("state", ""),
            "city": data.get("city", ""),
            "budget": data["budget"].name,
            "skills": data["skills"],
            "interests": data.get("interests", ""),
            "experience_level": data["experience"].name,
            "business_type": data["business_type"].name,
            "target_audience": customer,
            "team_size": team,
            "additional_requirements": data.get("additional_requirements", ""),
        }
