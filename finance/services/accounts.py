from decimal import Decimal

from django.db.models import Sum

from finance.models import FeeInvoice, FinancialTransaction


ZERO = Decimal("0.00")


def _balance(queryset):
    totals = queryset.aggregate(
        debit_total=Sum("debit"),
        credit_total=Sum("credit"),
    )

    return (
        (totals["debit_total"] or ZERO)
        - (totals["credit_total"] or ZERO)
    )


def get_student_balance(student):
    """
    Overall balance across all semesters and academic years.

    Positive: student owes the institution.
    Negative: institution owes the student.
    """
    transactions = FinancialTransaction.objects.filter(
        student=student,
        status=FinancialTransaction.Status.CONFIRMED,
    )
    return _balance(transactions)


def get_semester_balance(student, academic_year, semester):
    transactions = FinancialTransaction.objects.filter(
        student=student,
        academic_year=academic_year,
        semester=semester,
        status=FinancialTransaction.Status.CONFIRMED,
    )
    return _balance(transactions)


def get_invoice_balance(invoice):
    """
    Positive: amount still owed on the invoice.
    Zero: invoice settled.
    Negative: invoice has excess credit.
    """
    return _balance(
        FinancialTransaction.objects.filter(
            invoice=invoice,
            status=FinancialTransaction.Status.CONFIRMED,
        )
    )


def get_invoice_paid_amount(invoice):
    return FinancialTransaction.objects.filter(
        invoice=invoice,
        transaction_type=FinancialTransaction.TransactionType.PAYMENT,
        status=FinancialTransaction.Status.CONFIRMED,
    ).aggregate(total=Sum("credit"))["total"] or ZERO