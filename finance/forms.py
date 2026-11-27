from decimal import Decimal
from django import forms

from .models import FeeStructure


class FeeStructureForm(forms.ModelForm):
    class Meta:
        model = FeeStructure
        fields = [
            "course",
            "academic_year",
            "semester",
            "study_year",
            "amount",
            "description",
            "is_active",
        ]
        widgets = {
            "course": forms.Select(attrs={"class": "form-select"}),
            "academic_year": forms.Select(attrs={"class": "form-select"}),
            "semester": forms.Select(attrs={"class": "form-select"}),
            "study_year": forms.NumberInput(
                attrs={"class": "form-control", "min": 1}
            ),
            "amount": forms.NumberInput(
                attrs={
                    "class": "form-control",
                    "min": "0.01",
                    "step": "0.01",
                }
            ),
            "description": forms.TextInput(attrs={"class": "form-control"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        from school.models import AcademicYear, Course, Semester

        super().__init__(*args, **kwargs)
        self.fields["course"].queryset = Course.objects.filter(
            is_active=True
        ).order_by("name")
        self.fields["academic_year"].queryset = AcademicYear.objects.filter(
            is_active=True
        ).order_by("-start_date")
        self.fields["semester"].queryset = Semester.objects.filter(
            is_active=True
        ).select_related("academic_year")

    def clean(self):
        cleaned_data = super().clean()
        course = cleaned_data.get("course")
        academic_year = cleaned_data.get("academic_year")
        semester = cleaned_data.get("semester")
        study_year = cleaned_data.get("study_year")

        if (
            semester
            and academic_year
            and semester.academic_year_id != academic_year.pk
        ):
            self.add_error(
                "semester",
                "The semester must belong to the selected academic year.",
            )

        if course and study_year and study_year > course.duration_years:
            self.add_error(
                "study_year",
                "Study year cannot exceed the course duration.",
            )

        return cleaned_data


class BulkFeeSyncForm(forms.Form):
    courses = forms.ModelMultipleChoiceField(
        queryset=None,
        required=False,
        help_text="Leave blank to apply to all active courses.",
        widget=forms.SelectMultiple(attrs={"class": "form-select", "size": 5}),
    )
    academic_year = forms.ModelChoiceField(
        queryset=None,
        required=False,
        empty_label="All active academic years",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    semesters = forms.ModelMultipleChoiceField(
        queryset=None,
        required=False,
        help_text="Leave blank to apply to all active semesters in the chosen year.",
        widget=forms.SelectMultiple(attrs={"class": "form-select", "size": 5}),
    )
    study_year = forms.IntegerField(
        required=False,
        min_value=1,
        help_text="Leave blank to generate for all study years of each course.",
        widget=forms.NumberInput(attrs={"class": "form-control", "min": 1}),
    )
    default_amount = forms.DecimalField(
        min_value=Decimal("0.01"),
        max_digits=12,
        decimal_places=2,
        initial=Decimal("10000.00"),
        widget=forms.NumberInput(
            attrs={
                "class": "form-control",
                "min": "0.01",
                "step": "0.01",
            }
        ),
    )
    description = forms.CharField(
        max_length=255,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )
    update_existing_amount = forms.BooleanField(
        required=False,
        initial=False,
        label="Update amount on matching fee structures that already exist",
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )
    is_active = forms.BooleanField(
        required=False,
        initial=True,
        label="Mark created/synced fee structures as active",
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    def __init__(self, *args, **kwargs):
        from school.models import AcademicYear, Course, Semester

        super().__init__(*args, **kwargs)
        self.fields["courses"].queryset = Course.objects.filter(
            is_active=True
        ).order_by("name")
        self.fields["academic_year"].queryset = AcademicYear.objects.filter(
            is_active=True
        ).order_by("-start_date")
        self.fields["semesters"].queryset = Semester.objects.filter(
            is_active=True
        ).select_related("academic_year")


class InvoiceForm(forms.Form):
    student = forms.ModelChoiceField(
        queryset=None,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    fee_structure = forms.ModelChoiceField(
        queryset=None,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    due_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}),
    )

    def __init__(self, *args, **kwargs):
        from finance.models import FeeStructure
        from students.models import Student

        super().__init__(*args, **kwargs)
        self.fields["student"].queryset = Student.objects.select_related(
            "user"
        ).order_by("admission_number")
        self.fields["fee_structure"].queryset = FeeStructure.objects.filter(
            is_active=True
        ).select_related("course", "academic_year", "semester")


class PaymentForm(forms.Form):
    amount = forms.DecimalField(
        min_value=0.01,
        max_digits=12,
        decimal_places=2,
        widget=forms.NumberInput(
            attrs={
                "class": "form-control",
                "min": "0.01",
                "step": "0.01",
                "placeholder": "Enter amount in KES",
            }
        ),
    )


class AccountAdjustmentForm(forms.Form):
    DIRECTION_CHOICES = [
        ("DEBIT", "Increase amount owed (Debit)"),
        ("CREDIT", "Reduce amount owed / Give credit (Credit)"),
    ]

    student = forms.ModelChoiceField(
        queryset=None,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    course = forms.ModelChoiceField(
        queryset=None,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    academic_year = forms.ModelChoiceField(
        queryset=None,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    semester = forms.ModelChoiceField(
        queryset=None,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    study_year = forms.IntegerField(
        min_value=1,
        widget=forms.NumberInput(attrs={"class": "form-control", "min": 1}),
    )
    invoice = forms.ModelChoiceField(
        queryset=None,
        required=False,
        empty_label="No specific invoice",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    direction = forms.ChoiceField(
        choices=DIRECTION_CHOICES,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    amount = forms.DecimalField(
        min_value=0.01,
        max_digits=12,
        decimal_places=2,
        widget=forms.NumberInput(
            attrs={
                "class": "form-control",
                "min": "0.01",
                "step": "0.01",
            }
        ),
    )
    reason = forms.CharField(
        max_length=255,
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "Explain why this adjustment is necessary",
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        from finance.models import FeeInvoice
        from school.models import AcademicYear, Course, Semester
        from students.models import Student

        super().__init__(*args, **kwargs)
        self.fields["student"].queryset = Student.objects.select_related(
            "user"
        ).order_by("admission_number")
        self.fields["course"].queryset = Course.objects.all()
        self.fields["academic_year"].queryset = AcademicYear.objects.all()
        self.fields["semester"].queryset = Semester.objects.select_related(
            "academic_year"
        ).all()
        self.fields["invoice"].queryset = FeeInvoice.objects.select_related(
            "student", "fee_structure"
        ).all()
