from django import forms
from django.core.validators import MinValueValidator, MaxValueValidator

from .models import Assessment, AssessmentSubmission


class AssessmentForm(forms.ModelForm):

    class Meta:
        model = Assessment

        fields = [
            "assessment_type",
            "instructions",
            "due_date",
        ]

        widgets = {
            "assessment_type": forms.Select(
                attrs={
                    "class": "form-select",
                }
            ),

            "instructions": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 3,
                    "placeholder": "Enter assessment instructions.",
                }
            ),

            "due_date": forms.DateTimeInput(
                attrs={
                    "class": "form-control",
                    "type": "datetime-local",
                },
                format="%Y-%m-%dT%H:%M",
            ),
        }

    def __init__(self, *args, offering, **kwargs):
        super().__init__(*args, **kwargs)

        existing_types = set(
            Assessment.objects.filter(
                offering=offering
            ).values_list(
                "assessment_type",
                flat=True,
            )
        )

        available_choices = [
            choice
            for choice in Assessment.Type.choices
            if choice[0] not in existing_types
        ]

        self.fields["assessment_type"].choices = [
            ("", "Choose assessment")
        ] + available_choices

        self.fields["assessment_type"].label = "Assessment type"

        self.fields["instructions"].required = False
        self.fields["due_date"].required = False

        self.fields["due_date"].input_formats = [
            "%Y-%m-%dT%H:%M"
        ]


class AssessmentSubmissionForm(forms.ModelForm):

    class Meta:
        model = AssessmentSubmission

        fields = [
            "answer_text",
            "attachment",
        ]

        widgets = {
            "answer_text": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 6,
                    "placeholder": "Enter your answer here.",
                }
            ),

            "attachment": forms.ClearableFileInput(
                attrs={
                    "class": "form-control",
                }
            ),
        }

    def clean(self):
        cleaned_data = super().clean()

        answer_text = (
            cleaned_data.get("answer_text") or ""
        ).strip()

        attachment = cleaned_data.get("attachment")

        existing_attachment = (
            self.instance.attachment
            if self.instance and self.instance.pk
            else None
        )

        if (
            not answer_text
            and not attachment
            and not existing_attachment
        ):
            raise forms.ValidationError(
                "Enter an answer or attach a file before submitting."
            )

        return cleaned_data


class AssessmentMarkForm(forms.ModelForm):

    class Meta:
        model = AssessmentSubmission

        fields = [
            "marks",
            "feedback",
        ]

        widgets = {
            "marks": forms.NumberInput(
                attrs={
                    "class": "form-control",
                    "min": "0",
                    "step": "0.01",
                }
            ),

            "feedback": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 4,
                    "placeholder": "Optional feedback for the student.",
                }
            ),
        }

    def __init__(self, *args, assessment, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["marks"].required = True

        self.fields["marks"].label = (
            f"Marks awarded (out of {assessment.max_marks})"
        )

        self.fields["marks"].widget.attrs["max"] = str(
            assessment.max_marks
        )

        self.fields["marks"].validators = [
            MinValueValidator(0),
            MaxValueValidator(assessment.max_marks),
        ]

        self.fields["feedback"].required = False