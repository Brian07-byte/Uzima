from django import forms

from school.models import AcademicYear, Course, Semester
from students.models import Student

from .models import FeeInvoice, FeeStructure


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
            "study_year": forms.NumberInput(attrs={"class": "form-control", "min": 1}),
            "amount": forms.NumberInput(attrs={"class": "form-control", "min": "0.01", "step": "0.01"}),
            "description": forms.TextInput(attrs={"class": "form-control"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }


class InvoiceForm(forms.Form):
    student = forms.ModelChoiceField(
        queryset=Student.objects.select_related("user").order_by("admission_number"),
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    fee_structure = forms.ModelChoiceField(
        queryset=FeeStructure.objects.filter(is_active=True).select_related(
            "course", "academic_year", "semester"
        ),
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    due_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}),
    )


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
        queryset=Student.objects.select_related("user").order_by("admission_number"),
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    course = forms.ModelChoiceField(
        queryset=Course.objects.all(),
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    academic_year = forms.ModelChoiceField(
        queryset=AcademicYear.objects.all(),
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    semester = forms.ModelChoiceField(
        queryset=Semester.objects.select_related("academic_year").all(),
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    study_year = forms.IntegerField(
        min_value=1,
        widget=forms.NumberInput(attrs={"class": "form-control", "min": 1}),
    )
    invoice = forms.ModelChoiceField(
        queryset=FeeInvoice.objects.select_related("student", "fee_structure").all(),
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
            attrs={"class": "form-control", "min": "0.01", "step": "0.01"}
        ),
    )
    reason = forms.CharField(
        max_length=255,
        widget=forms.Textarea(attrs={
            "class": "form-control",
            "rows": 3,
            "placeholder": "Explain why this adjustment is necessary",
        }),
    )