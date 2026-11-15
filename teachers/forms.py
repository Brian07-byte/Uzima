
from django import forms
from django.contrib.auth import get_user_model

from .models import TeacherProfile, TeachingAssignment

User = get_user_model()


class TeacherRegistrationForm(forms.Form):
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    email = forms.EmailField()
    phone_number = forms.CharField(max_length=20, required=False)
    qualification = forms.CharField(max_length=150)
    specialization = forms.CharField(max_length=150, required=False)
    date_joined = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"})
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"

        if not self.is_bound:
            from django.utils import timezone
            self.fields["date_joined"].initial = timezone.localdate()

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()

        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(
                "An account with this email address already exists."
            )

        return email


class TeacherProfileForm(forms.ModelForm):
    class Meta:
        model = TeacherProfile
        fields = [
            "qualification",
            "specialization",
            "date_joined",
            "is_active",
        ]
        widgets = {
            "date_joined": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"


class TeachingAssignmentForm(forms.ModelForm):
    class Meta:
        model = TeachingAssignment
        fields = ["teacher", "offering"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["teacher"].queryset = (
            TeacherProfile.objects
            .filter(is_active=True)
            .select_related("user")
            .order_by("user__first_name", "user__last_name")
        )

        self.fields["offering"].queryset = (
            self.fields["offering"].queryset
            .filter(
                is_active=True,
                semester__is_active=True,
                academic_year__is_active=True,
            )
            .select_related(
                "course",
                "course_unit",
                "academic_year",
                "semester",
            )
            .order_by(
                "academic_year__name",
                "semester__semester_number",
                "course__name",
                "course_unit__name",
            )
        )

        self.fields["teacher"].empty_label = "Select teacher"
        self.fields["offering"].empty_label = "Select course unit offering"

        for field in self.fields.values():
            field.widget.attrs["class"] = "form-select"

    def clean(self):
        cleaned_data = super().clean()
        teacher = cleaned_data.get("teacher")
        offering = cleaned_data.get("offering")

        if teacher and offering:
            duplicate = TeachingAssignment.objects.filter(
                teacher=teacher,
                offering=offering,
            )

            if self.instance.pk:
                duplicate = duplicate.exclude(pk=self.instance.pk)

            if duplicate.exists():
                raise forms.ValidationError(
                    "This teacher is already assigned to this course unit offering."
                )

        return cleaned_data
