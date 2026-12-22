from django import forms
from django.db.models import Count

from accounts.models import User
from accounts.roles import Role


class AssignmentForm(forms.Form):

    # Only active, enrolled evaluation officers
    officer = forms.ModelChoiceField(
        label="Evaluation officer",

        queryset=User.objects.annotate(
            role_count=Count("groups")
        ).filter(
            role_count=1,
            groups__name=Role.EVALUATOR,
            is_active=True,
            is_superuser=False,
            staffdevice__isnull=False,
        ).order_by("email"),

        widget=forms.Select(
            attrs={"class": "form-select"}
        ),
    )


class ScoreForm(forms.Form):

    revision = forms.IntegerField(
        min_value=0,
        widget=forms.HiddenInput
    )

    technical = forms.IntegerField(
        min_value=0,
        max_value=100
    )

    financial = forms.IntegerField(
        min_value=0,
        max_value=100
    )

    remarks = forms.CharField(
        required=False,
        max_length=2000,
        widget=forms.Textarea(
            attrs={"rows": 5}
        )
    )

    confirm = forms.BooleanField(
        required=False,
        label="I have reviewed both scores and the documents."
    )

    def clean(self):

        data = super().clean()

        action = self.data.get("action")

        # Reject unsupported actions
        if action not in ("save", "finalize"):

            raise forms.ValidationError(
                "Choose save or finalize."
            )

        # Require justification before finalization
        if action == "finalize":

            if not data.get("remarks"):

                self.add_error(
                    "remarks",
                    "Explain both scores before finalizing."
                )

            if not data.get("confirm"):

                self.add_error(
                    "confirm",
                    "Confirm your review before finalizing."
                )

        return data