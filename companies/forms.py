from django import forms
from django.contrib.auth.password_validation import validate_password

from accounts.models import User
from documents.validators import validate_upload


class RegistrationForm(forms.Form):

    # Representative account
    email = forms.EmailField(
        label="Work email",
        max_length=254
    )

    phone = forms.CharField(
        label="Phone number",
        max_length=30
    )

    password = forms.CharField(
        min_length=12,
        max_length=128,
        strip=False,
        widget=forms.PasswordInput(
            attrs={"autocomplete": "new-password"}
        )
    )

    confirm = forms.CharField(
        label="Confirm password",
        max_length=128,
        strip=False,
        widget=forms.PasswordInput(
            attrs={"autocomplete": "new-password"}
        )
    )

    # Company information
    name = forms.CharField(
        label="Company name",
        max_length=200
    )

    ssm_number = forms.CharField(
        label="SSM registration number",
        max_length=32
    )

    address = forms.CharField(
        label="Registered address",
        max_length=500,
        widget=forms.Textarea(
            attrs={"rows": 2}
        )
    )

    # Required company documents
    certificate = forms.FileField(
        label="SSM certificate",
        validators=[validate_upload]
    )

    profile = forms.FileField(
        label="Company profile",
        validators=[validate_upload]
    )

    def clean(self):

        data = super().clean()

        password = data.get("password")

        # Confirm password consistency
        if password and data.get("confirm") != password:

            self.add_error(
                "confirm",
                "The passwords must match."
            )

        # Apply configured Django password policies
        if password and data.get("email"):

            try:

                validate_password(
                    password,
                    User(email=data["email"])
                )

            except forms.ValidationError as exc:

                self.add_error("password", exc)

        return data