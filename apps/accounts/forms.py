from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, SetPasswordForm
from django.contrib.auth.password_validation import validate_password

from .models import UserProfile

User = get_user_model()

INPUT_ATTRS = {"class": "form-input"}


class EmailLoginForm(AuthenticationForm):
    """Login form that presents the email address as the username field."""

    username = forms.EmailField(
        label="Email address",
        widget=forms.EmailInput(attrs={**INPUT_ATTRS, "autocomplete": "email", "autofocus": True}),
    )
    password = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(attrs={**INPUT_ATTRS, "autocomplete": "current-password"}),
    )

    error_messages = {
        "invalid_login": "Enter a valid email address and password.",
        "inactive": "This account is inactive.",
    }


class RegistrationForm(forms.ModelForm):
    password1 = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(attrs={**INPUT_ATTRS, "autocomplete": "new-password"}),
        help_text="At least 10 characters. Avoid common passwords.",
    )
    password2 = forms.CharField(
        label="Confirm password",
        strip=False,
        widget=forms.PasswordInput(attrs={**INPUT_ATTRS, "autocomplete": "new-password"}),
    )

    class Meta:
        model = User
        fields = ["first_name", "last_name", "email"]
        widgets = {
            "first_name": forms.TextInput(attrs={**INPUT_ATTRS, "autocomplete": "given-name"}),
            "last_name": forms.TextInput(attrs={**INPUT_ATTRS, "autocomplete": "family-name"}),
            "email": forms.EmailInput(attrs={**INPUT_ATTRS, "autocomplete": "email"}),
        }
        labels = {"first_name": "First name", "last_name": "Last name", "email": "Email address"}

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def clean(self):
        cleaned = super().clean()
        password1 = cleaned.get("password1")
        password2 = cleaned.get("password2")
        if password1 and password2 and password1 != password2:
            self.add_error("password2", "The two passwords do not match.")
        if password1:
            candidate = User(email=cleaned.get("email", ""), first_name=cleaned.get("first_name", ""),
                             last_name=cleaned.get("last_name", ""))
            try:
                validate_password(password1, user=candidate)
            except forms.ValidationError as exc:
                self.add_error("password1", exc)
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password1"])
        if commit:
            user.save()
        return user


class AdminUserCreationForm(forms.ModelForm):
    """Creation form for the Django admin (email-based, no username field)."""

    password1 = forms.CharField(label="Password", strip=False, widget=forms.PasswordInput)
    password2 = forms.CharField(label="Password confirmation", strip=False, widget=forms.PasswordInput)

    class Meta:
        model = User
        fields = ("email", "first_name", "last_name")

    def clean_password2(self):
        password1 = self.cleaned_data.get("password1")
        password2 = self.cleaned_data.get("password2")
        if password1 and password2 and password1 != password2:
            raise forms.ValidationError("The two password fields didn't match.")
        return password2

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get("password1")
        if password:
            try:
                validate_password(password, user=User(email=cleaned.get("email", "")))
            except forms.ValidationError as exc:
                self.add_error("password1", exc)
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password1"])
        if commit:
            user.save()
        return user


class ProfileForm(forms.ModelForm):
    first_name = forms.CharField(max_length=150, required=False, label="First name",
                                 widget=forms.TextInput(attrs=INPUT_ATTRS))
    last_name = forms.CharField(max_length=150, required=False, label="Last name",
                                widget=forms.TextInput(attrs=INPUT_ATTRS))

    class Meta:
        model = UserProfile
        fields = ["phone", "country", "state", "city"]
        widgets = {
            "phone": forms.TextInput(attrs=INPUT_ATTRS),
            "country": forms.TextInput(attrs=INPUT_ATTRS),
            "state": forms.TextInput(attrs=INPUT_ATTRS),
            "city": forms.TextInput(attrs=INPUT_ATTRS),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        user = self.instance.user
        self.fields["first_name"].initial = user.first_name
        self.fields["last_name"].initial = user.last_name

    def save(self, commit=True):
        profile = super().save(commit=False)
        user = profile.user
        user.first_name = self.cleaned_data.get("first_name", "").strip()
        user.last_name = self.cleaned_data.get("last_name", "").strip()
        if commit:
            user.save(update_fields=["first_name", "last_name"])
            profile.save()
        return profile


class StyledSetPasswordForm(SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.update(INPUT_ATTRS)
