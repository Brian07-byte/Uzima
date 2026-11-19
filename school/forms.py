
from django import forms

from .models import (
    AcademicYear,
    Semester,
    Course,
    CourseUnit,
    CourseUnitOffering,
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


class AcademicYearForm(BootstrapModelForm):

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


class SemesterForm(BootstrapModelForm):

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


class CourseForm(BootstrapModelForm):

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
