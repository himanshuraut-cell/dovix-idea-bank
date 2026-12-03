from django import forms

from .models import BudgetRange, BusinessSector, BusinessType, Country

INPUT = {"class": "form-input"}


class ValidationForm(forms.Form):
    business_name = forms.CharField(
        label="Business idea or product name", max_length=120, required=False,
        widget=forms.TextInput(attrs={**INPUT, "placeholder": "For example: Neighbourhood Tutor Connect"}),
    )
    business_description = forms.CharField(
        label="Describe the idea", max_length=2000, required=False,
        widget=forms.Textarea(attrs={**INPUT, "rows": 5,
                                     "placeholder": "What do you sell or offer, to whom, and how will it work?"}),
        help_text="The more detail you give, the more specific the report.",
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
        queryset=BudgetRange.objects.filter(is_active=True), label="Estimated budget",
        required=False, empty_label="Choose a budget", widget=forms.Select(attrs=INPUT),
    )
    target_customers = forms.CharField(
        label="Target customers", max_length=500, required=False,
        widget=forms.TextInput(attrs={**INPUT, "placeholder": "For example: parents of students in grades 6 to 10"}),
    )
    business_type = forms.ModelChoiceField(
        queryset=BusinessType.objects.filter(is_active=True), label="Business model",
        required=False, empty_label="Choose online, offline or hybrid", widget=forms.Select(attrs=INPUT),
    )

    # Advanced options (optional)
    state = forms.CharField(label="State", max_length=100, required=False, widget=forms.TextInput(attrs=INPUT))
    city = forms.CharField(label="City", max_length=100, required=False, widget=forms.TextInput(attrs=INPUT))
    team_size = forms.CharField(label="Team size", max_length=100, required=False,
                                widget=forms.TextInput(attrs={**INPUT, "placeholder": "For example: 2 founders"}))
    additional_info = forms.CharField(
        label="Additional information", max_length=1000, required=False,
        widget=forms.Textarea(attrs={**INPUT, "rows": 3,
                                     "placeholder": "Anything else the report should consider"}),
    )

    ADVANCED_FIELDS = ["state", "city", "team_size", "additional_info"]

    def to_variables(self):
        data = self.cleaned_data
        return {
            "business_name": data.get("business_name", ""),
            "business_description": data.get("business_description", ""),
            "industry": data["industry"].name if data.get("industry") else "",
            "country": data["country"].name if data.get("country") else "",
            "state": data.get("state", ""),
            "city": data.get("city", ""),
            "budget": data["budget"].name if data.get("budget") else "",
            "target_audience": data.get("target_customers", ""),
            "business_type": data["business_type"].name if data.get("business_type") else "",
            "team_size": data.get("team_size", ""),
            "additional_requirements": data.get("additional_info", ""),
        }


def initial_from_names(values):
    """Build form initial values from variable-style names (used by handoffs and earlier reports).

    Lookup fields hold names in the source, so they are matched back to their records here.
    """
    def pk(model, name):
        if not name:
            return None
        found = model.objects.filter(name=name).first()
        return found.pk if found else None

    return {
        "business_name": values.get("business_name", ""),
        "business_description": values.get("business_description", ""),
        # Discovery can store several sectors ("A, B"); pre-fill the first one that matches.
        "industry": next((pk(BusinessSector, name.strip()) for name in str(values.get("industry") or "").split(",")
                          if pk(BusinessSector, name.strip())), None),
        "country": pk(Country, values.get("country")),
        "budget": pk(BudgetRange, values.get("budget")),
        "business_type": pk(BusinessType, values.get("business_type")),
        "target_customers": values.get("target_audience", ""),
        "state": values.get("state", ""),
        "city": values.get("city", ""),
        "team_size": values.get("team_size", ""),
        "additional_info": values.get("additional_requirements", ""),
    }
