import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q


class FeeStructure(models.Model):
    course = models.ForeignKey(
        "school.Course",
        on_delete=models.PROTECT,
        related_name="fee_structures",
    )
    academic_year = models.ForeignKey(
        "school.AcademicYear",
        on_delete=models.PROTECT,
        related_name="fee_structures",
    )
    semester = models.ForeignKey(
        "school.Semester",
        on_delete=models.PROTECT,
        related_name="fee_structures",
    )
    study_year = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)]
    )
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(0.01)],
    )
    description = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="fee_structures_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = [
            "-academic_year__name",
            "course__name",
            "study_year",
            "semester__name",
        ]
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "course",
                    "academic_year",
                    "semester",
                    "study_year",
                ],
                name="unique_course_semester_fee",
            ),
            models.CheckConstraint(
                condition=Q(amount__gt=0),
                name="fee_structure_amount_positive",
            ),
            models.CheckConstraint(
                condition=Q(study_year__gte=1),
                name="fee_structure_study_year_positive",
            ),
        ]

    def clean(self):
        errors = {}

        if (
            self.semester_id
            and self.academic_year_id
            and self.semester.academic_year_id != self.academic_year_id
        ):
            errors["semester"] = (
                "The semester must belong to the selected academic year."
            )

        if (
            self.course_id
            and self.study_year
            and self.study_year > self.course.duration_years
        ):
            errors["study_year"] = (
                "Study year cannot exceed the course duration."
            )

        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return (
            f"{self.course.name} - Year {self.study_year} - "
            f"{self.academic_year.name} - {self.semester.name}"
        )


class FeeInvoice(models.Model):
    class Status(models.TextChoices):
        ISSUED = "ISSUED", "Issued"
        CANCELLED = "CANCELLED", "Cancelled"

    student = models.ForeignKey(
        "students.Student",
        on_delete=models.PROTECT,
        related_name="fee_invoices",
    )
    fee_structure = models.ForeignKey(
        FeeStructure,
        on_delete=models.PROTECT,
        related_name="invoices",
    )
    invoice_number = models.CharField(
        max_length=40,
        unique=True,
        blank=True,
    )
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(0.01)],
    )
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.ISSUED,
    )
    due_date = models.DateField(null=True, blank=True)
    issued_at = models.DateTimeField(auto_now_add=True)
    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="fee_invoices_issued",
    )

    class Meta:
        ordering = ["-issued_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["student", "fee_structure"],
                name="unique_student_fee_invoice",
            ),
            models.CheckConstraint(
                condition=Q(amount__gt=0),
                name="fee_invoice_amount_positive",
            ),
        ]

    def clean(self):
        if not self.fee_structure_id or not self.student_id:
            return

        fee = self.fee_structure

        enrollment_exists = self.student.enrollments.filter(
            course=fee.course,
            academic_year=fee.academic_year,
            study_year=fee.study_year,
            status="ACTIVE",
        ).exists()

        if not enrollment_exists:
            raise ValidationError({
                "student": (
                    "The student must be actively enrolled in the "
                    "course, academic year and study year for this invoice."
                )
            })

        if self.amount and self.amount != fee.amount:
            raise ValidationError({
                "amount": "The invoice amount must match its fee structure."
            })

    def save(self, *args, **kwargs):
        if not self.invoice_number:
            self.invoice_number = f"UZI-{uuid.uuid4().hex[:16].upper()}"

        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.invoice_number} - {self.student.admission_number}"


class FinancialTransaction(models.Model):
    class TransactionType(models.TextChoices):
        CHARGE = "CHARGE", "Fee Charge"
        PAYMENT = "PAYMENT", "Student Payment"
        CREDIT = "CREDIT", "Student Credit"
        REFUND = "REFUND", "Refund"
        ADJUSTMENT = "ADJUSTMENT", "Account Adjustment"
        REVERSAL = "REVERSAL", "Transaction Reversal"

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        CONFIRMED = "CONFIRMED", "Confirmed"
        FAILED = "FAILED", "Failed"
        CANCELLED = "CANCELLED", "Cancelled"

    class PaymentMethod(models.TextChoices):
        CASH = "CASH", "Cash"
        MPESA = "MPESA", "M-Pesa"
        BANK = "BANK", "Bank"
        CHEQUE = "CHEQUE", "Cheque"
        OTHER = "OTHER", "Other"
        SIMULATED = "SIMULATED", "Local Simulated Payment"

    student = models.ForeignKey(
        "students.Student",
        on_delete=models.PROTECT,
        related_name="financial_transactions",
    )
    invoice = models.ForeignKey(
        FeeInvoice,
        on_delete=models.PROTECT,
        related_name="transactions",
        null=True,
        blank=True,
    )
    course = models.ForeignKey(
        "school.Course",
        on_delete=models.PROTECT,
        related_name="financial_transactions",
    )
    academic_year = models.ForeignKey(
        "school.AcademicYear",
        on_delete=models.PROTECT,
        related_name="financial_transactions",
    )
    semester = models.ForeignKey(
        "school.Semester",
        on_delete=models.PROTECT,
        related_name="financial_transactions",
    )
    study_year = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)]
    )
    fee_structure = models.ForeignKey(
        FeeStructure,
        on_delete=models.PROTECT,
        related_name="transactions",
        null=True,
        blank=True,
    )
    reference = models.CharField(
        max_length=40,
        unique=True,
        blank=True,
    )
    transaction_type = models.CharField(
        max_length=15,
        choices=TransactionType.choices,
    )
    description = models.CharField(max_length=255)
    debit = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    credit = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    payment_method = models.CharField(
        max_length=10,
        choices=PaymentMethod.choices,
        blank=True,
    )
    payment_reference = models.CharField(max_length=100, blank=True)
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.PENDING,
    )
    reversal_of = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        related_name="reversals",
        null=True,
        blank=True,
    )
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="financial_transactions_recorded",
    )
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="financial_transactions_confirmed",
        null=True,
        blank=True,
    )
    transaction_date = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-transaction_date", "-id"]
        indexes = [
            models.Index(
                fields=["student", "status", "transaction_date"],
                name="finance_student_status_idx",
            ),
            models.Index(
                fields=["student", "academic_year", "semester"],
                name="finance_student_semester_idx",
            ),
            models.Index(
                fields=["transaction_type", "status"],
                name="finance_type_status_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(debit__gt=0, credit=0)
                    | Q(credit__gt=0, debit=0)
                ),
                name="finance_one_positive_entry",
            ),
            models.CheckConstraint(
                condition=Q(study_year__gte=1),
                name="finance_transaction_study_year_positive",
            ),
            models.UniqueConstraint(
                fields=["reversal_of"],
                condition=Q(reversal_of__isnull=False),
                name="finance_one_reversal_per_transaction",
            ),
            models.UniqueConstraint(
                fields=["payment_reference"],
                condition=~Q(payment_reference=""),
                name="finance_unique_payment_reference",
            ),
        ]

    def clean(self):
        errors = {}

        if (
            self.semester_id
            and self.academic_year_id
            and self.semester.academic_year_id != self.academic_year_id
        ):
            errors["semester"] = (
                "The semester must belong to the selected academic year."
            )

        if self.transaction_type == self.TransactionType.CHARGE:
            if self.debit <= 0 or self.credit != 0:
                errors["debit"] = "A fee charge must have a positive debit only."
            if not self.invoice_id:
                errors["invoice"] = "A fee charge must belong to an invoice."

        elif self.transaction_type == self.TransactionType.PAYMENT:
            if self.credit <= 0 or self.debit != 0:
                errors["credit"] = "A payment must have a positive credit only."
            if not self.invoice_id:
                errors["invoice"] = "A student payment must belong to an invoice."

        elif self.transaction_type == self.TransactionType.CREDIT:
            if self.credit <= 0 or self.debit != 0:
                errors["credit"] = "A credit must have a positive credit only."

        elif self.transaction_type == self.TransactionType.REFUND:
            if self.debit <= 0 or self.credit != 0:
                errors["debit"] = "A refund must have a positive debit only."

        if self.invoice_id:
            invoice = self.invoice

            if (
                invoice.student_id != self.student_id
                or invoice.fee_structure.course_id != self.course_id
                or invoice.fee_structure.academic_year_id != self.academic_year_id
                or invoice.fee_structure.semester_id != self.semester_id
                or invoice.fee_structure.study_year != self.study_year
            ):
                errors["invoice"] = (
                    "The invoice must match the transaction's student "
                    "and academic details."
                )

        if self.fee_structure_id:
            fee = self.fee_structure

            if (
                fee.course_id != self.course_id
                or fee.academic_year_id != self.academic_year_id
                or fee.semester_id != self.semester_id
                or fee.study_year != self.study_year
            ):
                errors["fee_structure"] = (
                    "The fee structure must match the transaction's "
                    "course, academic year, semester and study year."
                )

        if self.reversal_of_id:
            original = self.reversal_of

            if original.status != self.Status.CONFIRMED:
                errors["reversal_of"] = (
                    "Only confirmed transactions can be reversed."
                )

            if original.student_id != self.student_id:
                errors["reversal_of"] = (
                    "The reversal must belong to the original transaction's student."
                )

            if (
                self.debit != original.credit
                or self.credit != original.debit
                or self.invoice_id != original.invoice_id
            ):
                errors["reversal_of"] = (
                    "The reversal must exactly reverse the original transaction."
                )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = f"UZF-{uuid.uuid4().hex[:16].upper()}"

        super().save(*args, **kwargs)

    def __str__(self):
        return (
            f"{self.reference} - {self.student.admission_number} - "
            f"{self.get_transaction_type_display()}"
        )