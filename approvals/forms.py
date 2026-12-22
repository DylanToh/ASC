from django import forms
from django.db.models import Count

from accounts.models import User
from accounts.roles import Role

from .models import ApprovalDecision


class PanelForm(forms.Form):

    def __init__(self, *args, **kwargs):

        super().__init__(*args, **kwargs)

        # Retrieve active, MFA-enrolled committee members
        members = User.objects.annotate(
            total=Count("groups")
        ).filter(
            total=1,
            groups__name=Role.COMMITTEE,
            is_active=True,
            is_superuser=False,
            staffdevice__isnull=False,
        ).order_by("email")

        # Generate one selection field for each level
        for level in (1, 2, 3):

            self.fields[f"level{level}"] = (
                forms.ModelChoiceField(
                    label=f"Level {level}",
                    queryset=members,
                    widget=forms.Select(
                        attrs={"class": "form-select"}
                    ),
                )
            )

    def clean(self):

        data = super().clean()

        if not self.errors:

            ids = [
                data[f"level{i}"].pk
                for i in (1, 2, 3)
            ]

            # Prevent duplicate committee members
            if len(set(ids)) != 3:

                raise forms.ValidationError(
                    "Choose three different committee members."
                )

            data["members"] = ids

        return data


class DecisionForm(forms.Form):

    level = forms.IntegerField(
        min_value=1,
        max_value=3,
        widget=forms.HiddenInput
    )

    outcome = forms.ChoiceField(
        choices=[
            ("", "Select a decision"),
            *ApprovalDecision.Outcome.choices
        ],
        widget=forms.Select(
            attrs={"class": "form-select"}
        ),
    )

    remarks = forms.CharField(
        required=False,
        max_length=1000,
        widget=forms.Textarea(
            attrs={"rows": 4}
        )
    )

    confirm = forms.BooleanField(
        label="I confirm this decision is final."
    )

    def clean(self):

        data = super().clean()

        # Require an explanation for rejection
        if (
            data.get("outcome") == "reject"
            and not data.get("remarks")
        ):

            self.add_error(
                "remarks",
                "Provide a rejection reason."
            )

        return data