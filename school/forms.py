from decimal import Decimal
from django import forms

from .models import (
    AcademicYear,
    Course,
    CourseUnit,
    CourseUnitOffering,
    Semester,
)


class BootstrapModelForm(forms.ModelForm):
    """
    Applies consistent Bootstrap classes to model form fields.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        for field in self.fields.values():
            widget = field.widget

            if isinstance(widget, forms.CheckboxInput):
                widget.attrs["class"] = "form-check-input"

            elif isinstance(widget, forms.Select):
                widget.attrs["class"] = "form-select"

            else:
                widget.attrs["class"] = "form-control"

            if isinstance(widget, forms.DateInput):
                widget.attrs["type"] = "date"

            if field.required:
                widget.attrs["required"] = True


class FeeSyncMixin(forms.Form):
    sync_fees = forms.BooleanField(
        required=False,
        initial=True,
        label="Create/sync fee structures automatically",
    )
    default_fee_amount = forms.DecimalField(
        required=False,
        initial=Decimal("10000.00"),
        min_value=Decimal("0.01"),
        max_digits=12,
        decimal_places=2,
        label="Default fee amount (KES)",
    )
    overwrite_existing_fees = forms.BooleanField(
        required=False,
        initial=False,
        label="Overwrite amounts on existing matching fee structures",
    )

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("sync_fees") and not cleaned_data.get("default_fee_amount"):
            self.add_error(
                "default_fee_amount",
                "Enter a default fee amount when syncing fee structures.",
            )
        return cleaned_data


class AcademicYearForm(FeeSyncMixin, BootstrapModelForm):

    class Meta:
        model = AcademicYear
        fields = [
            "name",
            "start_date",
            "end_date",
            "is_current",
            "is_active",
        ]

        widgets = {
            "name": forms.TextInput(
                attrs={"placeholder": "Example: 2026/2027"}
            ),
            "start_date": forms.DateInput(),
            "end_date": forms.DateInput(),
        }


class SemesterForm(FeeSyncMixin, BootstrapModelForm):

    class Meta:
        model = Semester
        fields = [
            "academic_year",
            "name",
            "semester_number",
            "start_date",
            "end_date",
            "is_current",
            "is_active",
        ]

        widgets = {
            "name": forms.TextInput(
                attrs={"placeholder": "Example: Semester 1"}
            ),
        }


class CourseForm(FeeSyncMixin, BootstrapModelForm):

    class Meta:
        model = Course
        fields = [
            "code",
            "name",
            "description",
            "duration_years",
            "is_active",
        ]

        widgets = {
            "code": forms.TextInput(
                attrs={"placeholder": "Example: DBIT"}
            ),
            "name": forms.TextInput(
                attrs={"placeholder": "Enter course name"}
            ),
            "description": forms.Textarea(
                attrs={"rows": 3}
            ),
        }


class CourseUnitForm(BootstrapModelForm):

    class Meta:
        model = CourseUnit
        fields = [
            "code",
            "name",
            "description",
            "credit_hours",
            "is_active",
        ]

        widgets = {
            "code": forms.TextInput(
                attrs={"placeholder": "Example: BIT 210"}
            ),
            "name": forms.TextInput(
                attrs={"placeholder": "Enter course unit name"}
            ),
            "description": forms.Textarea(
                attrs={"rows": 3}
            ),
        }


class CourseUnitOfferingForm(BootstrapModelForm):

    class Meta:
        model = CourseUnitOffering
        fields = [
            "course",
            "course_unit",
            "academic_year",
            "semester",
            "study_year",
            "planned_lessons",
            "is_active",
        ]

        widgets = {
            "planned_lessons": forms.NumberInput(
                attrs={
                    "min": 1,
                    "placeholder": "Example: 12",
                }
            ),
        }

    def clean_planned_lessons(self):
        planned_lessons = self.cleaned_data.get("planned_lessons")

        if planned_lessons is None or planned_lessons < 1:
            raise forms.ValidationError(
                "The planned number of lessons must be at least 1."
            )

        return planned_lessons