import uuid
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from finance.models import (
    FeeInvoice,
    FeeStructure,
    FinancialTransaction,
)
from students.models import Student, StudentEnrollment

from .accounts import get_invoice_balance


ZERO = Decimal("0.00")


def _require_finance_user(user):
    if not user or not user.is_authenticated:
        raise ValidationError("Authentication is required.")

    if user.is_superuser:
        return

    if getattr(user, "role", None) not in {"ADMIN", "FINANCE"}:
        raise ValidationError(
            "Only administrators and finance officers can manage fee structures and invoices."
        )


def _positive_amount(amount):
    try:
        value = Decimal(str(amount))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError("Enter a valid amount.")

    if not value.is_finite() or value <= ZERO:
        raise ValidationError("The amount must be greater than zero.")

    value = value.quantize(Decimal("0.01"))

    if value <= ZERO:
        raise ValidationError("The amount must be at least KES 0.01.")

    return value


def _validate_enrollment(student, fee):
    exists = StudentEnrollment.objects.filter(
        student=student,
        course=fee.course,
        academic_year=fee.academic_year,
        study_year=fee.study_year,
        status=StudentEnrollment.Status.ACTIVE,
    ).exists()

    if not exists:
        raise ValidationError(
            "The student is not actively enrolled in the course, "
            "academic year and study year for this fee."
        )


@transaction.atomic
def create_fee_invoice(student, fee_structure, issued_by, due_date=None):
    """
    Creates one invoice per student and fee structure.
    The invoice charge is immediately posted to the student's ledger.
    """
    _require_finance_user(issued_by)

    student = Student.objects.select_for_update().get(pk=student.pk)
    fee = FeeStructure.objects.select_for_update().get(pk=fee_structure.pk)

    if not fee.is_active:
        raise ValidationError("This fee structure is inactive.")

    _validate_enrollment(student, fee)

    invoice = FeeInvoice.objects.filter(
        student=student,
        fee_structure=fee,
    ).first()

    if invoice:
        if invoice.status == FeeInvoice.Status.CANCELLED:
            raise ValidationError(
                "This invoice was cancelled. Create a new fee structure "
                "if a new invoice is required."
            )
        return invoice

    invoice = FeeInvoice(
        student=student,
        fee_structure=fee,
        amount=fee.amount,
        due_date=due_date,
        issued_by=issued_by,
    )
    invoice.full_clean()
    invoice.save()

    charge = FinancialTransaction(
        student=student,
        invoice=invoice,
        course=fee.course,
        academic_year=fee.academic_year,
        semester=fee.semester,
        study_year=fee.study_year,
        fee_structure=fee,
        transaction_type=FinancialTransaction.TransactionType.CHARGE,
        description=f"Invoice {invoice.invoice_number}",
        debit=fee.amount,
        credit=ZERO,
        status=FinancialTransaction.Status.CONFIRMED,
        recorded_by=issued_by,
        confirmed_by=issued_by,
        confirmed_at=timezone.now(),
    )
    charge.full_clean()
    charge.save()

    return invoice


@transaction.atomic
def simulate_student_payment(
    invoice_id,
    student,
    amount,
    successful=True,
):
    """
    Local-development payment simulator.

    The student can pay only their own invoice.
    Successful simulated payments are automatically confirmed.
    Failed simulated payments are recorded but do not affect balances.

    `successful` is an internal simulation parameter. Do not expose it
    as a student-controlled form field.
    """
    student = Student.objects.select_for_update().get(pk=student.pk)

    invoice = FeeInvoice.objects.select_for_update().select_related(
        "fee_structure"
    ).get(pk=invoice_id)

    if invoice.student_id != student.pk:
        raise ValidationError("You cannot pay another student's invoice.")

    if invoice.status != FeeInvoice.Status.ISSUED:
        raise ValidationError("This invoice is not available for payment.")

    amount = _positive_amount(amount)

    outstanding = get_invoice_balance(invoice)

    if outstanding <= ZERO:
        raise ValidationError("This invoice has no outstanding balance.")

    if amount > outstanding:
        raise ValidationError(
            f"Payment exceeds the outstanding invoice balance of KES {outstanding:,.2f}."
        )

    payment_reference = f"SIM-{uuid.uuid4().hex[:16].upper()}"

    payment = FinancialTransaction(
        student=student,
        invoice=invoice,
        course=invoice.fee_structure.course,
        academic_year=invoice.fee_structure.academic_year,
        semester=invoice.fee_structure.semester,
        study_year=invoice.fee_structure.study_year,
        fee_structure=invoice.fee_structure,
        transaction_type=FinancialTransaction.TransactionType.PAYMENT,
        description=f"Local simulated payment for {invoice.invoice_number}",
        debit=ZERO,
        credit=amount,
        payment_method=FinancialTransaction.PaymentMethod.SIMULATED,
        payment_reference=payment_reference,
        status=(
            FinancialTransaction.Status.CONFIRMED
            if successful
            else FinancialTransaction.Status.FAILED
        ),
        recorded_by=student.user,
        confirmed_at=timezone.now() if successful else None,
    )

    payment.full_clean()
    payment.save()

    return payment


@transaction.atomic
def reverse_transaction(transaction_id, recorded_by, reason):
    """
    Creates an opposite ledger entry for a confirmed transaction.
    Does not delete or edit the original transaction.
    """
    _require_finance_user(recorded_by)

    original = FinancialTransaction.objects.select_for_update().get(
        pk=transaction_id
    )

    if original.status != FinancialTransaction.Status.CONFIRMED:
        raise ValidationError("Only confirmed transactions can be reversed.")

    if original.reversals.exists():
        raise ValidationError("This transaction has already been reversed.")

    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("Provide a reason for the reversal.")

    reversal = FinancialTransaction(
        student=original.student,
        invoice=original.invoice,
        course=original.course,
        academic_year=original.academic_year,
        semester=original.semester,
        study_year=original.study_year,
        fee_structure=original.fee_structure,
        transaction_type=FinancialTransaction.TransactionType.REVERSAL,
        description=f"Reversal of {original.reference}: {reason}",
        debit=original.credit,
        credit=original.debit,
        payment_method=original.payment_method,
        payment_reference="",
        status=FinancialTransaction.Status.CONFIRMED,
        reversal_of=original,
        recorded_by=recorded_by,
        confirmed_by=recorded_by,
        confirmed_at=timezone.now(),
    )

    reversal.full_clean()
    reversal.save()

    return reversal

@transaction.atomic
def create_account_adjustment(
    student,
    course,
    academic_year,
    semester,
    study_year,
    amount,
    direction,
    recorded_by,
    reason,
    invoice=None,
):
    _require_finance_user(recorded_by)

    student = Student.objects.select_for_update().get(pk=student.pk)
    amount = _positive_amount(amount)
    reason = (reason or "").strip()

    if not reason:
        raise ValidationError("An adjustment reason is required.")

    if direction not in {"DEBIT", "CREDIT"}:
        raise ValidationError("Select a valid adjustment direction.")

    if not StudentEnrollment.objects.filter(
        student=student,
        course=course,
        academic_year=academic_year,
        study_year=study_year,
    ).exists():
        raise ValidationError(
            "The student has no enrollment matching these academic details."
        )

    if invoice:
        invoice = FeeInvoice.objects.select_for_update().get(pk=invoice.pk)

        if invoice.student_id != student.pk:
            raise ValidationError("The invoice belongs to another student.")

        fee = invoice.fee_structure

        if (
            fee.course_id != course.pk
            or fee.academic_year_id != academic_year.pk
            or fee.semester_id != semester.pk
            or fee.study_year != study_year
        ):
            raise ValidationError(
                "The selected invoice does not match the adjustment details."
            )

    adjustment = FinancialTransaction(
        student=student,
        invoice=invoice,
        course=course,
        academic_year=academic_year,
        semester=semester,
        study_year=study_year,
        fee_structure=invoice.fee_structure if invoice else None,
        transaction_type=FinancialTransaction.TransactionType.ADJUSTMENT,
        description=f"Account adjustment: {reason}",
        debit=amount if direction == "DEBIT" else ZERO,
        credit=amount if direction == "CREDIT" else ZERO,
        status=FinancialTransaction.Status.CONFIRMED,
        recorded_by=recorded_by,
        confirmed_by=recorded_by,
        confirmed_at=timezone.now(),
    )

    adjustment.full_clean()
    adjustment.save()

    return adjustment