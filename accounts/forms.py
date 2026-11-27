from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import PasswordChangeForm

User = get_user_model()


class SimplePasswordChangeForm(PasswordChangeForm):
    """
    Allows changing to any non-empty password without complexity or length rules.
    """

    password_validators = []

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field_name in ("new_password1", "new_password2"):
            if field_name in self.fields:
                self.fields[field_name].help_text = ""
                self.fields[field_name].widget.attrs.pop("minlength", None)

    def clean_new_password1(self):
        password = self.cleaned_data.get("new_password1")
        if not password:
            raise forms.ValidationError("Please enter a password.")
        return password


class FinanceOfficerRegistrationForm(forms.ModelForm):
    class Meta:
        model = User
        fields = [
            "username",
            "first_name",
            "last_name",
            "email",
            "phone_number",
        ]
        widgets = {
            "username": forms.TextInput(attrs={"class": "form-control"}),
            "first_name": forms.TextInput(attrs={"class": "form-control"}),
            "last_name": forms.TextInput(attrs={"class": "form-control"}),
            "email": forms.EmailInput(attrs={"class": "form-control"}),
            "phone_number": forms.TextInput(attrs={"class": "form-control"}),
        }
