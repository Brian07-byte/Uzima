from django import forms
from django.forms import formset_factory

from .models import AttendanceRecord, AttendanceSession


class AttendanceSessionForm(forms.ModelForm):
    lesson_number = forms.IntegerField(
        required=False,
        min_value=1,
        widget=forms.NumberInput(
            attrs={
                "min": 1,
                "class": "form-control",
                "placeholder": "Auto-assigned if blank",
            }
        ),
    )

    class Meta:
        model = AttendanceSession
        fields = [
            "session_date",
            "lesson_number",
            "topic",
        ]

        widgets = {
            "session_date": forms.DateInput(
                attrs={
                    "type": "date",
                    "class": "form-control",
                }
            ),
            "topic": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "Enter the lesson topic",
                }
            ),
        }

    def clean_lesson_number(self):
        lesson_number = self.cleaned_data.get("lesson_number")

        if lesson_number is not None and lesson_number < 1:
            raise forms.ValidationError(
                "Lesson number must be at least 1."
            )

        return lesson_number


class AttendanceMarkForm(forms.Form):
    enrollment_id = forms.IntegerField(
        widget=forms.HiddenInput()
    )

    status = forms.ChoiceField(
        choices=AttendanceRecord.Status.choices,
        widget=forms.Select(
            attrs={
                "class": "form-select form-select-sm",
            }
        ),
    )

    remarks = forms.CharField(
        required=False,
        max_length=255,
        widget=forms.TextInput(
            attrs={
                "class": "form-control form-control-sm",
                "placeholder": "Optional remarks",
            }
        ),
    )

    def clean_enrollment_id(self):
        enrollment_id = self.cleaned_data["enrollment_id"]

        if enrollment_id <= 0:
            raise forms.ValidationError(
                "Invalid student enrollment."
            )

        return enrollment_id


AttendanceMarkFormSet = forms.formset_factory(
    AttendanceMarkForm,
    extra=0,
    min_num=0,
    validate_min=False,
    max_num=1000,
    validate_max=True,
)