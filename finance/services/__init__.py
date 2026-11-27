from decimal import Decimal
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

ZERO = Decimal("0.00")


@transaction.atomic
def sync_fee_structures(
    *,
    created_by,
    courses=None,
    academic_year=None,
    semesters=None,
    study_year=None,
    default_amount=Decimal("10000.00"),
    update_existing_amount=False,
    description="",
    is_active=True,
):
    """
    Create missing FeeStructure rows for courses, semesters, and study years,
    and optionally update existing amounts.
    """
    from finance.models import FeeStructure
    from school.models import Course, Semester

    if default_amount is None or default_amount <= ZERO:
        raise ValidationError("Default fee amount must be greater than zero.")

    if courses is not None:
        course_ids = [c.pk if hasattr(c, "pk") else c for c in courses]
        course_qs = Course.objects.filter(pk__in=course_ids, is_active=True)
    else:
        course_qs = Course.objects.filter(is_active=True)

    if semesters is not None:
        semester_ids = [s.pk if hasattr(s, "pk") else s for s in semesters]
        semester_qs = Semester.objects.filter(
            pk__in=semester_ids,
            is_active=True,
            academic_year__is_active=True,
        ).select_related("academic_year")
    elif academic_year is not None:
        semester_qs = Semester.objects.filter(
            academic_year=academic_year,
            is_active=True,
            academic_year__is_active=True,
        ).select_related("academic_year")
    else:
        semester_qs = Semester.objects.filter(
            is_active=True,
            academic_year__is_active=True,
        ).select_related("academic_year")

    created_count = 0
    updated_count = 0
    skipped_count = 0

    for course in course_qs:
        target_years = (
            [study_year]
            if study_year is not None
            else list(range(1, course.duration_years + 1))
        )

        for semester in semester_qs:
            for yr in target_years:
                if yr < 1 or yr > course.duration_years:
                    continue

                fee, created = FeeStructure.objects.get_or_create(
                    course=course,
                    academic_year=semester.academic_year,
                    semester=semester,
                    study_year=yr,
                    defaults={
                        "amount": default_amount,
                        "description": description
                        or f"{course.code} Year {yr} - {semester.name}",
                        "is_active": is_active,
                        "created_by": created_by,
                    },
                )

                if created:
                    created_count += 1
                elif update_existing_amount:
                    fee.amount = default_amount
                    if description:
                        fee.description = description
                    fee.is_active = is_active
                    fee.full_clean()
                    fee.save(
                        update_fields=[
                            "amount",
                            "description",
                            "is_active",
                            "updated_at",
                        ]
                    )
                    updated_count += 1
                else:
                    skipped_count += 1

    return {
        "created": created_count,
        "updated": updated_count,
        "skipped": skipped_count,
    }


def get_invoice_paid_amount(invoice):
    from finance.models import FinancialTransaction

    return (
        FinancialTransaction.objects.filter(
            invoice=invoice,
            transaction_type=FinancialTransaction.TransactionType.PAYMENT,
            status=FinancialTransaction.Status.CONFIRMED,
            reversals__isnull=True,
        ).aggregate(total=Sum("credit"))["total"]
        or ZERO
    )


def get_invoice_balance(invoice):
    from finance.models import FeeInvoice

    if invoice.status == FeeInvoice.Status.CANCELLED:
        return ZERO
    return invoice.amount - get_invoice_paid_amount(invoice)


def get_student_balance(student):
    from finance.models import FinancialTransaction

    totals = FinancialTransaction.objects.filter(
        student=student,
        status=FinancialTransaction.Status.CONFIRMED,
    ).aggregate(
        debits=Sum("debit"),
        credits=Sum("credit"),
    )
    return (totals["debits"] or ZERO) - (totals["credits"] or ZERO)


@transaction.atomic
def create_fee_invoice(*, student, fee_structure, issued_by, due_date=None):
    from finance.models import FeeInvoice, FinancialTransaction

    if not fee_structure.is_active:
        raise ValidationError(
            "Cannot issue an invoice from an inactive fee structure."
        )

    invoice = FeeInvoice(
        student=student,
        fee_structure=fee_structure,
        amount=fee_structure.amount,
        due_date=due_date,
        issued_by=issued_by,
    )
    invoice.full_clean()
    invoice.save()

    FinancialTransaction.objects.create(
        student=student,
        invoice=invoice,
        course=fee_structure.course,
        academic_year=fee_structure.academic_year,
        semester=fee_structure.semester,
        study_year=fee_structure.study_year,
        transaction_type=FinancialTransaction.TransactionType.CHARGE,
        description=f"Fee charge for {fee_structure}",
        debit=fee_structure.amount,
        credit=ZERO,
        fee_structure=fee_structure,
        status=FinancialTransaction.Status.CONFIRMED,
        recorded_by=issued_by,
        confirmed_by=issued_by,
        confirmed_at=timezone.now(),
    )
    return invoice


@transaction.atomic
def simulate_student_payment(*, invoice_id, student, amount):
    from finance.models import FeeInvoice, FinancialTransaction

    if amount is None or amount <= ZERO:
        raise ValidationError("Payment amount must be greater than zero.")

    invoice = FeeInvoice.objects.select_related(
        "fee_structure__course",
        "fee_structure__academic_year",
        "fee_structure__semester",
    ).get(pk=invoice_id, student=student)

    balance = get_invoice_balance(invoice)
    if amount > balance:
        raise ValidationError("Payment amount cannot exceed invoice balance.")

    fee = invoice.fee_structure
    return FinancialTransaction.objects.create(
        student=student,
        invoice=invoice,
        course=fee.course,
        academic_year=fee.academic_year,
        semester=fee.semester,
        study_year=fee.study_year,
        transaction_type=FinancialTransaction.TransactionType.PAYMENT,
        description=f"Simulated payment for {invoice.invoice_number}",
        debit=ZERO,
        credit=amount,
        fee_structure=fee,
        payment_method=FinancialTransaction.PaymentMethod.SIMULATED,
        payment_reference=f"SIM-{timezone.now().strftime('%Y%m%d%H%M%S')}-{invoice.pk}",
        status=FinancialTransaction.Status.CONFIRMED,
        recorded_by=student.user,
        confirmed_by=student.user,
        confirmed_at=timezone.now(),
    )


@transaction.atomic
def create_account_adjustment(
    *,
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
    from finance.models import FinancialTransaction

    if amount is None or amount <= ZERO:
        raise ValidationError("Adjustment amount must be greater than zero.")

    debit = amount if direction == "DEBIT" else ZERO
    credit = amount if direction == "CREDIT" else ZERO
    tx_type = (
        FinancialTransaction.TransactionType.ADJUSTMENT
        if direction == "DEBIT"
        else FinancialTransaction.TransactionType.CREDIT
    )

    tx = FinancialTransaction(
        student=student,
        invoice=invoice,
        course=course,
        academic_year=academic_year,
        semester=semester,
        study_year=study_year,
        transaction_type=tx_type,
        description=reason,
        debit=debit,
        credit=credit,
        status=FinancialTransaction.Status.CONFIRMED,
        recorded_by=recorded_by,
        confirmed_by=recorded_by,
        confirmed_at=timezone.now(),
    )
    tx.full_clean()
    tx.save()
    return tx


__all__ = [
    "ZERO",
    "sync_fee_structures",
    "get_invoice_paid_amount",
    "get_invoice_balance",
    "get_student_balance",
    "create_fee_invoice",
    "simulate_student_payment",
    "create_account_adjustment",
]