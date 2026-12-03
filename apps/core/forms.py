from django import forms

INPUT_ATTRS = {"class": "form-input"}


class ContactForm(forms.Form):
    name = forms.CharField(max_length=120, label="Your name", widget=forms.TextInput(attrs=INPUT_ATTRS))
    email = forms.EmailField(label="Email address", widget=forms.EmailInput(attrs=INPUT_ATTRS))
    subject = forms.CharField(max_length=160, label="Subject", widget=forms.TextInput(attrs=INPUT_ATTRS))
    message = forms.CharField(
        label="Message",
        min_length=10,
        max_length=3000,
        widget=forms.Textarea(attrs={**INPUT_ATTRS, "rows": 6}),
    )
    # Honeypot field: hidden from people, filled in only by simple bots.
    website = forms.CharField(required=False, widget=forms.HiddenInput)

    def clean_website(self):
        if self.cleaned_data.get("website"):
            raise forms.ValidationError("Spam detected.")
        return ""
