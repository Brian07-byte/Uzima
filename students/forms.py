from django import forms
from django.contrib.auth import get_user_model
from django.utils import timezone

from school.models import AcademicYear, Course, Semester

from .models import Student


User = get_user_model()


class StudentRegistrationForm(forms.Form):
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    email = forms.EmailField()
    phone_number = forms.CharField(max_length=20, required=False)

    admission_date = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"})
    )
    date_of_birth = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    gender = forms.ChoiceField(
        choices=[("", "Select gender")] + list(Student.Gender.choices),
        required=False,
    )
    address = forms.CharField(max_length=255, required=False)
    guardian_name = forms.CharField(max_length=150, required=False)
    guardian_phone = forms.CharField(max_length=20, required=False)

    course = forms.ModelChoiceField(
        queryset=Course.objects.filter(is_active=True),
        empty_label="Select course",
    )
    academic_year = forms.ModelChoiceField(
        queryset=AcademicYear.objects.filter(is_active=True),
        empty_label="Select academic year",
    )
    semester = forms.ModelChoiceField(
        queryset=Semester.objects.filter(
            is_active=True,
            academic_year__is_active=True,
        ).select_related("academic_year"),
        empty_label="Select semester",
    )
    study_year = forms.IntegerField(min_value=1, initial=1)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if not self.is_bound:
            self.fields["admission_date"].initial = timezone.localdate()

        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"

        for name in (
            "gender",
            "course",
            "academic_year",
            "semester",
        ):
            self.fields[name].widget.attrs["class"] = "form-select"

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()

        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(
                "An account with this email address already exists."
            )

        return email

    def clean(self):
        cleaned_data = super().clean()

        course = cleaned_data.get("course")
        academic_year = cleaned_data.get("academic_year")
        semester = cleaned_data.get("semester")
        study_year = cleaned_data.get("study_year")
        date_of_birth = cleaned_data.get("date_of_birth")
        admission_date = cleaned_data.get("admission_date")

        if course and study_year:
            if study_year > course.duration_years:
                self.add_error(
                    "study_year",
                    "Study year cannot exceed the course duration.",
                )

        if academic_year and semester:
            if semester.academic_year_id != academic_year.pk:
                self.add_error(
                    "semester",
                    "The selected semester does not belong to the selected academic year.",
                )

            if not semester.is_active:
                self.add_error(
                    "semester",
                    "The selected semester is inactive.",
                )

        if date_of_birth and admission_date:
            if date_of_birth >= admission_date:
                self.add_error(
                    "date_of_birth",
                    "Date of birth must be before the admission date.",
                )

        return cleaned_data