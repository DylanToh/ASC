from decimal import Decimal

from django import forms

from documents.models import Document

from .models import TenderCategory


class TenderForm(forms.Form):

    reference = forms.CharField(
        max_length=40
    )

    category = forms.ModelChoiceField(
        queryset=TenderCategory.objects.filter(
            is_active=True
        ).order_by("name")
    )

    title = forms.CharField(
        max_length=200
    )

    description = forms.CharField(
        widget=forms.Textarea(
            attrs={"rows": 4}
        )
    )

    opens_at = forms.DateTimeField(
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local"}
        )
    )

    closes_at = forms.DateTimeField(
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local"}
        )
    )


class BidForm(forms.Form):

    proposal = forms.CharField(
        label="Proposal summary",
        widget=forms.Textarea(
            attrs={"rows": 5}
        )
    )

    amount = forms.DecimalField(
        label="Bid amount (RM)",
        max_digits=15,
        decimal_places=2,
        min_value=Decimal("0.01")
    )

    offer = forms.FileField(
        label="Proposal document",
        required=False
    )

    evidence = forms.FileField(
        label="Supporting document",
        required=False
    )

    replace = forms.ModelChoiceField(
        label="Supporting file to replace",
        required=False,
        queryset=Document.objects.none(),
        empty_label="Add a new file"
    )

    def __init__(self, bid, *args, **kwargs):

        super().__init__(*args, **kwargs)

        field = self.fields["replace"]

        field.queryset = bid.documents.filter(
            kind=Document.Kind.SUPPORTING
        )

        field.label_from_instance = (
            lambda doc: f"Supporting document #{doc.pk}"
        )

    def clean(self):

        data = super().clean()

        if data.get("replace") and not data.get("evidence"):

            self.add_error(
                "evidence",
                "Select the replacement file."
            )

        return data