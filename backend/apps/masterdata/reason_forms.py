"""Present one business-facing reason type while retaining the recording schema."""

from django import forms

from .models import PauseClassification, ReasonCode

REASON_TYPES = (
    ("UNPLANNED_DOWNTIME", "Unplanned downtime"),
    ("PLANNED_NON_PRODUCTION", "Planned non-production"),
    ("TEMPORARY_PAUSE", "Short interruption / temporary pause"),
    ("UNKNOWN_INTERRUPTION", "Other / unknown interruption"),
    ("SCRAP", "Scrap"),
    ("REWORK", "Rework"),
    ("SUSPEND", "Suspend job"),
)
LEGACY_TYPES = (
    ("LEGACY_DOWNTIME", "Legacy sensor downtime (not available to operators)"),
    ("LEGACY_PLANNED", "Legacy planned sensor downtime (not available to operators)"),
)
TYPE_LABELS = dict(REASON_TYPES + LEGACY_TYPES)
QUALITY_DISPOSITIONS = (
    ("FIRST_PASS_SCRAP", "Scrap during production"),
    ("REWORK_SCRAP", "Scrap after rework"),
    ("REWORK_REQUIRED", "Rework required"),
    ("REWORK_ACCEPTED", "Accepted after rework"),
    ("FIRST_PASS_GOOD", "First-pass accepted"),
)
QUALITY_DEFAULTS = {
    ReasonCode.Kind.SCRAP: ["FIRST_PASS_SCRAP", "REWORK_SCRAP"],
    ReasonCode.Kind.REWORK: ["REWORK_REQUIRED"],
}


def reason_type(reason):
    if reason.kind == ReasonCode.Kind.PAUSE:
        return reason.classification
    if reason.kind == ReasonCode.Kind.DOWNTIME:
        return "LEGACY_PLANNED" if reason.is_planned_stop else "LEGACY_DOWNTIME"
    return reason.kind


def reason_fields(value):
    """Derive the technical kind, classification and legacy flag from one choice."""
    if value in PauseClassification.values:
        return ReasonCode.Kind.PAUSE, value, False
    if value in dict(LEGACY_TYPES):
        return ReasonCode.Kind.DOWNTIME, "", value == "LEGACY_PLANNED"
    return value, "", False


class ReasonCodeForm(forms.ModelForm):
    reason_type = forms.ChoiceField(
        label="Reason type",
        choices=REASON_TYPES,
        initial="UNPLANNED_DOWNTIME",
        help_text=(
            "Choose Unplanned downtime for breakdowns, missing material or other unexpected "
            "stops. It appears under Report downtime. Planned non-production needs calendar "
            "or supervisor confirmation; short interruptions also reduce Availability."
        ),
    )
    operator_selectable = forms.BooleanField(
        label="Show to operators",
        required=False,
        help_text="Untick for supervisor-only reasons. Only active reasons appear in production.",
    )
    applies_to = forms.MultipleChoiceField(
        label="Quality outcomes (optional)",
        choices=QUALITY_DISPOSITIONS,
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text=(
            "Only for scrap or rework. Leave empty for the usual outcomes: scrap during "
            "production or after rework, or rework required."
        ),
    )

    class Meta:
        model = ReasonCode
        fields = (
            "site", "code", "name", "reason_type", "category", "description",
            "operator_selectable", "is_active", "applies_to", "parent",
        )
        labels = {"category": "Reporting group (optional)", "is_active": "Active"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance._state.adding:
            self.initial["operator_selectable"] = True
        else:
            value = reason_type(self.instance)
            self.initial["reason_type"] = value
            # Existing sensor placeholders remain editable, but new reasons should use
            # the actual production workflow rather than the unused sensor catalogue.
            if self.instance.kind == ReasonCode.Kind.DOWNTIME:
                self.fields["reason_type"].choices = REASON_TYPES + (
                    (value, TYPE_LABELS[value]),
                )

    def clean(self):
        data = super().clean()
        value = data.get("reason_type")
        if not value:
            return data
        kind, classification, planned = reason_fields(value)
        self.instance.kind = kind
        self.instance.classification = classification
        self.instance.is_planned_stop = planned
        if kind == ReasonCode.Kind.DOWNTIME:
            data["operator_selectable"] = False
        if kind in QUALITY_DEFAULTS:
            allowed = (
                {"FIRST_PASS_SCRAP", "REWORK_SCRAP"} if kind == ReasonCode.Kind.SCRAP else
                {"REWORK_REQUIRED", "REWORK_ACCEPTED", "FIRST_PASS_GOOD"}
            )
            selected = data.get("applies_to") or []
            if set(selected) - allowed:
                self.add_error("applies_to", "Choose outcomes that match the reason type.")
            else:
                data["applies_to"] = selected or QUALITY_DEFAULTS[kind].copy()
        else:
            data["applies_to"] = []

        # ModelForm excludes derived fields from constraint validation. Catch the
        # normal duplicate-code case on the form, while keeping the database guard.
        site, code = data.get("site"), data.get("code")
        if site and code and ReasonCode.objects.filter(
            site=site, kind=kind, code=code,
        ).exclude(pk=self.instance.pk).exists():
            group = "Report downtime" if kind == ReasonCode.Kind.PAUSE else TYPE_LABELS[value]
            self.add_error("code", f"This code is already used for {group} at this site.")
        return data

    class Media:
        js = ("masterdata/reason-code-form.js",)
