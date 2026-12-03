import re

from django import forms

INPUT = {"class": "form-input"}
ICON_RE = re.compile(r"^fa-(solid|regular|brands) fa-[a-z0-9-]+$")


class ExecutionStartForm(forms.Form):
    business_start_date = forms.DateField(
        label="Business start date", required=False, widget=forms.DateInput(attrs={**INPUT, "type": "date"}),
        help_text="When you begin work on this business. Leave blank if not decided.",
    )
    target_launch_date = forms.DateField(
        label="Target launch date", required=False, widget=forms.DateInput(attrs={**INPUT, "type": "date"}),
    )

    def clean(self):
        cleaned = super().clean()
        start, launch = cleaned.get("business_start_date"), cleaned.get("target_launch_date")
        if start and launch and launch < start:
            self.add_error("target_launch_date", "The launch date cannot be before the start date.")
        return cleaned


class DepartmentForm(forms.Form):
    name = forms.CharField(label="Department name", max_length=120, widget=forms.TextInput(attrs=INPUT))
    description = forms.CharField(label="Description", required=False, max_length=1000,
                                  widget=forms.Textarea(attrs={**INPUT, "rows": 2}))
    icon_class = forms.CharField(
        label="Icon", required=False, max_length=80,
        widget=forms.TextInput(attrs={**INPUT, "placeholder": "fa-solid fa-coins"}),
        help_text="A Font Awesome class such as fa-solid fa-coins. Leave blank for the default.",
    )
    objectives = forms.CharField(label="Objectives", required=False, max_length=2000,
                                 widget=forms.Textarea(attrs={**INPUT, "rows": 3}),
                                 help_text="One objective per line.")

    def clean_icon_class(self):
        icon = self.cleaned_data.get("icon_class", "").strip()
        if icon and not ICON_RE.match(icon):
            raise forms.ValidationError("Use a Font Awesome class such as fa-solid fa-coins.")
        return icon
