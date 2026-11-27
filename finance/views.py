import calendar
from decimal import Decimal
from functools import wraps
from io import BytesIO
from xml.sax.saxutils import escape

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from school.models import AcademicYear, Course, Semester
from students.models import Student

from .forms import (
    AccountAdjustmentForm,
    BulkFeeSyncForm,
    FeeStructureForm,
    InvoiceForm,
    PaymentForm,
)
from .models import FeeInvoice, FeeStructure, FinancialTransaction
from .services import (
    create_account_adjustment,
    create_fee_invoice,
    get_invoice_balance,
    get_invoice_paid_amount,
    get_student_balance,
    simulate_student_payment,
    sync_fee_structures,
)

ZERO = Decimal("0.00")


def finance_staff_required(view_func):
    @login_required
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        role = (
            "ADMIN"
            if request.user.is_superuser
            else request.user.role
        )

        if role not in {"ADMIN", "FINANCE"}:
            raise PermissionDenied

        return view_func(request, *args, **kwargs)

    return wrapper


def admin_required(view_func):
    @login_required
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        role = (
            "ADMIN"
            if request.user.is_superuser
            else request.user.role
        )

        if role != "ADMIN":
            raise PermissionDenied

        return view_func(request, *args, **kwargs)

    return wrapper


def student_required(view_func):
    @login_required
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if request.user.role != "STUDENT":
            raise PermissionDenied

        return view_func(request, *args, **kwargs)

    return wrapper


def _student_profile(user):
    if user.role != "STUDENT":
        raise PermissionDenied

    return get_object_or_404(
        Student.objects.select_related("user"),
        user=user,
    )


def _finance_error(request, error):
    if isinstance(error, ValidationError):
        for message in error.messages:
            messages.error(request, message)
    else:
        messages.error(
            request,
            "The operation could not be completed.",
        )


def _invoice_data(invoices):
    return [
        {
            "invoice": invoice,
            "paid": get_invoice_paid_amount(invoice),
            "balance": get_invoice_balance(invoice),
        }
        for invoice in invoices
    ]


def _build_statement_rows(student, transactions):
    first_transaction = transactions.first()
    opening_balance = ZERO

    if first_transaction:
        opening_balance = get_student_balance_before(
            student,
            first_transaction,
        )

    running_balance = opening_balance
    statement_rows = []

    for item in transactions:
        if item.status == FinancialTransaction.Status.CONFIRMED:
            running_balance += item.debit - item.credit

        statement_rows.append({
            "transaction": item,
            "running_balance": running_balance,
        })

    return opening_balance, running_balance, statement_rows


def get_student_balance_before(student, first_transaction):
    previous_transactions = FinancialTransaction.objects.filter(
        student=student,
        status=FinancialTransaction.Status.CONFIRMED,
    ).filter(
        Q(transaction_date__lt=first_transaction.transaction_date)
        | Q(
            transaction_date=first_transaction.transaction_date,
            id__lt=first_transaction.id,
        )
    )

    totals = previous_transactions.aggregate(
        debit_total=Sum("debit"),
        credit_total=Sum("credit"),
    )

    return (
        (totals["debit_total"] or ZERO)
        - (totals["credit_total"] or ZERO)
    )


@finance_staff_required
def dashboard(request):
    today = timezone.localdate()
    confirmed = FinancialTransaction.objects.filter(
        status=FinancialTransaction.Status.CONFIRMED,
    )

    payments = confirmed.filter(
        transaction_type=FinancialTransaction.TransactionType.PAYMENT,
        reversals__isnull=True,
    )
    payment_total = payments.aggregate(total=Sum("credit"))["total"] or ZERO
    collections_today = payments.filter(
        transaction_date__date=today,
    ).aggregate(total=Sum("credit"))["total"] or ZERO
    collections_this_month = payments.filter(
        transaction_date__year=today.year,
        transaction_date__month=today.month,
    ).aggregate(total=Sum("credit"))["total"] or ZERO

    charge_total = confirmed.filter(
        transaction_type=FinancialTransaction.TransactionType.CHARGE,
    ).aggregate(total=Sum("debit"))["total"] or ZERO

    issued_invoices = FeeInvoice.objects.filter(
        status=FeeInvoice.Status.ISSUED,
    ).select_related(
        "student__user",
        "fee_structure__course",
        "fee_structure__academic_year",
        "fee_structure__semester",
    )

    total_outstanding = ZERO
    paid_invoices = 0
    outstanding_invoices = 0
    overdue_invoices = 0
    outstanding_invoice_rows = []

    for invoice in issued_invoices:
        balance = max(get_invoice_balance(invoice), ZERO)
        if balance == ZERO:
            paid_invoices += 1
            continue

        outstanding_invoices += 1
        total_outstanding += balance
        row = {"invoice": invoice, "balance": balance}
        outstanding_invoice_rows.append(row)
        if invoice.due_date and invoice.due_date < today:
            overdue_invoices += 1

    outstanding_invoice_rows.sort(
        key=lambda row: (
            row["invoice"].due_date is None,
            row["invoice"].due_date or today,
            -row["balance"],
        )
    )

    method_rows = payments.values("payment_method").annotate(
        total=Sum("credit"),
    ).order_by("-total")
    payment_method_chart = {
        "labels": [
            dict(FinancialTransaction.PaymentMethod.choices).get(
                row["payment_method"],
                row["payment_method"] or "Unspecified",
            )
            for row in method_rows
        ],
        "values": [float(row["total"] or ZERO) for row in method_rows],
    }

    month_labels = []
    month_values = []
    for offset in reversed(range(6)):
        month_number = today.month - offset
        year_number = today.year
        while month_number <= 0:
            month_number += 12
            year_number -= 1

        month_labels.append(calendar.month_abbr[month_number])
        month_total = payments.filter(
            transaction_date__year=year_number,
            transaction_date__month=month_number,
        ).aggregate(total=Sum("credit"))["total"] or ZERO
        month_values.append(float(month_total))

    balance_rows = confirmed.values(
        "student_id",
        "student__admission_number",
        "student__user__first_name",
        "student__user__last_name",
    ).annotate(
        debits=Sum("debit"),
        credits=Sum("credit"),
    )

    outstanding_students = []
    students_with_balance = 0
    total_student_debt = ZERO
    for row in balance_rows:
        balance = (row["debits"] or ZERO) - (row["credits"] or ZERO)
        if balance > ZERO:
            students_with_balance += 1
            total_student_debt += balance
            outstanding_students.append({
                "admission_number": row["student__admission_number"],
                "name": (
                    f'{row["student__user__first_name"]} '
                    f'{row["student__user__last_name"]}'
                ).strip(),
                "balance": balance,
            })

    outstanding_students.sort(
        key=lambda item: item["balance"],
        reverse=True,
    )

    status_rows = FinancialTransaction.objects.values("status").annotate(
        total=Count("pk"),
    )
    status_map = {row["status"]: row["total"] for row in status_rows}
    status_labels = [
        label
        for value, label in FinancialTransaction.Status.choices
        if status_map.get(value, 0)
    ]
    status_values = [
        status_map[value]
        for value, label in FinancialTransaction.Status.choices
        if status_map.get(value, 0)
    ]

    context = {
        "query": request.GET.get("q", "").strip(),
        "today": today,
        "total_students": Student.objects.count(),
        "total_fee_structures": FeeStructure.objects.count(),
        "active_fee_structures": FeeStructure.objects.filter(is_active=True).count(),
        "total_invoices": issued_invoices.count(),
        "outstanding_invoices": outstanding_invoices,
        "paid_invoices": paid_invoices,
        "overdue_invoices": overdue_invoices,
        "total_outstanding": total_outstanding,
        "total_collections": payment_total,
        "collections_today": collections_today,
        "collections_this_month": collections_this_month,
        "total_charges": charge_total,
        "students_with_balance": students_with_balance,
        "total_student_debt": total_student_debt,
        "pending_transactions": FinancialTransaction.objects.filter(
            status=FinancialTransaction.Status.PENDING,
        ).count(),
        "failed_transactions": FinancialTransaction.objects.filter(
            status=FinancialTransaction.Status.FAILED,
        ).count(),
        "recent_transactions": FinancialTransaction.objects.select_related(
            "student__user", "invoice", "recorded_by",
        ).order_by("-transaction_date", "-pk")[:10],
        "monthly_collection_chart": {
            "labels": month_labels,
            "values": month_values,
        },
        "payment_method_chart": payment_method_chart,
        "transaction_status_chart": {
            "labels": status_labels,
            "values": status_values,
        },
        "outstanding_students": outstanding_students[:7],
        "outstanding_invoices_list": outstanding_invoice_rows[:6],
        "invoice_collection_chart": {
            "labels": ["Settled", "Outstanding"],
            "values": [paid_invoices, outstanding_invoices],
        },
    }

    return render(request, "finance/dashboard.html", context)


@finance_staff_required
def fee_structure_list(request):
    course_id = request.GET.get("course", "").strip()
    academic_year_id = request.GET.get("academic_year", "").strip()
    semester_id = request.GET.get("semester", "").strip()

    fees = FeeStructure.objects.select_related(
        "course",
        "academic_year",
        "semester",
    )

    if course_id:
        fees = fees.filter(course_id=course_id)
    if academic_year_id:
        fees = fees.filter(academic_year_id=academic_year_id)
    if semester_id:
        fees = fees.filter(semester_id=semester_id)

    return render(
        request,
        "finance/fee_structure_list.html",
        {
            "fee_structures": fees,
            "courses": Course.objects.order_by("name"),
            "academic_years": AcademicYear.objects.order_by("-start_date"),
            "semesters": Semester.objects.select_related("academic_year").order_by(
                "academic_year__name", "semester_number"
            ),
            "selected_course": course_id,
            "selected_academic_year": academic_year_id,
            "selected_semester": semester_id,
        },
    )


@admin_required
def fee_structure_create(request):
    initial = {}
    course_id = request.GET.get("course", "").strip()
    if course_id.isdigit():
        initial["course"] = int(course_id)

    form = FeeStructureForm(request.POST or None, initial=initial)

    if request.method == "POST" and form.is_valid():
        fee = form.save(commit=False)
        fee.created_by = request.user

        try:
            fee.full_clean()
            fee.save()
            messages.success(
                request,
                "Fee structure created successfully.",
            )
            return redirect("finance:fee_structure_list")
        except ValidationError as error:
            _finance_error(request, error)

    return render(
        request,
        "finance/fee_structure_form.html",
        {
            "form": form,
            "heading": "Create Fee Structure",
            "submit_label": "Save Fee Structure",
        },
    )


@admin_required
def fee_structure_update(request, pk):
    fee = get_object_or_404(FeeStructure, pk=pk)
    form = FeeStructureForm(request.POST or None, instance=fee)

    if request.method == "POST" and form.is_valid():
        updated_fee = form.save(commit=False)
        try:
            updated_fee.full_clean()
            updated_fee.save()
            messages.success(
                request,
                "Fee structure updated successfully.",
            )
            return redirect("finance:fee_structure_list")
        except ValidationError as error:
            _finance_error(request, error)

    return render(
        request,
        "finance/fee_structure_form.html",
        {
            "form": form,
            "heading": "Update Fee Structure",
            "submit_label": "Save Changes",
        },
    )


@admin_required
def fee_structure_bulk_sync(request):
    form = BulkFeeSyncForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            result = sync_fee_structures(
                created_by=request.user,
                courses=data["courses"] if data["courses"] else None,
                academic_year=data["academic_year"],
                semesters=data["semesters"] if data["semesters"] else None,
                study_year=data["study_year"],
                default_amount=data["default_amount"],
                update_existing_amount=data["update_existing_amount"],
                description=data["description"],
                is_active=data["is_active"],
            )
            messages.success(
                request,
                f"Fee structures synced: {result['created']} created, "
                f"{result['updated']} updated, {result['skipped']} unchanged.",
            )
            return redirect("finance:fee_structure_list")
        except ValidationError as error:
            _finance_error(request, error)

    return render(
        request,
        "finance/fee_structure_bulk_sync.html",
        {"form": form},
    )


@finance_staff_required
def student_search(request):
    query = request.GET.get("q", "").strip()
    students = Student.objects.none()

    if query:
        students = Student.objects.filter(
            Q(admission_number__icontains=query)
            | Q(user__first_name__icontains=query)
            | Q(user__last_name__icontains=query)
            | Q(user__email__icontains=query)
        ).select_related(
            "user"
        ).order_by("admission_number")[:50]

    return render(
        request,
        "finance/student_search.html",
        {
            "query": query,
            "students": students,
        },
    )


@finance_staff_required
def student_account(request, student_id):
    student = get_object_or_404(
        Student.objects.select_related("user"),
        pk=student_id,
    )

    invoices = FeeInvoice.objects.filter(
        student=student,
    ).select_related(
        "fee_structure__course",
        "fee_structure__academic_year",
        "fee_structure__semester",
    ).order_by("-issued_at")

    context = {
        "student": student,
        "overall_balance": get_student_balance(student),
        "invoices": _invoice_data(invoices),
        "recent_transactions": FinancialTransaction.objects.filter(
            student=student,
        ).select_related(
            "invoice",
            "recorded_by",
        ).order_by("-transaction_date")[:15],
    }

    return render(
        request,
        "finance/student_account.html",
        context,
    )


@finance_staff_required
def student_statement(request, student_id):
    student = get_object_or_404(
        Student.objects.select_related("user"),
        pk=student_id,
    )

    all_transactions = FinancialTransaction.objects.filter(
        student=student,
    )

    transactions = all_transactions.select_related(
        "invoice",
        "academic_year",
        "semester",
        "recorded_by",
    )

    academic_year_id = request.GET.get("academic_year")
    semester_id = request.GET.get("semester")

    if academic_year_id:
        transactions = transactions.filter(
            academic_year_id=academic_year_id,
        )

    if semester_id:
        transactions = transactions.filter(
            semester_id=semester_id,
        )

    transactions = transactions.order_by(
        "transaction_date",
        "id",
    )

    opening_balance, closing_balance, statement_rows = (
        _build_statement_rows(student, transactions)
    )

    academic_years = all_transactions.values_list(
        "academic_year_id",
        "academic_year__name",
    ).distinct()

    return render(
        request,
        "finance/fee_statement.html",
        {
            "student": student,
            "transactions": statement_rows,
            "opening_balance": opening_balance,
            "closing_balance": closing_balance,
            "overall_balance": get_student_balance(student),
            "academic_years": academic_years,
            "selected_academic_year": academic_year_id,
            "selected_semester": semester_id,
        },
    )


@finance_staff_required
def invoice_create(request):
    form = InvoiceForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        try:
            invoice = create_fee_invoice(
                student=form.cleaned_data["student"],
                fee_structure=form.cleaned_data["fee_structure"],
                issued_by=request.user,
                due_date=form.cleaned_data["due_date"],
            )

            messages.success(
                request,
                f"Invoice {invoice.invoice_number} is ready.",
            )

            return redirect(
                "finance:student_account",
                student_id=invoice.student_id,
            )

        except ValidationError as error:
            _finance_error(request, error)

    return render(
        request,
        "finance/invoice_form.html",
        {"form": form},
    )


@finance_staff_required
def adjustment_create(request):
    form = AccountAdjustmentForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data

        try:
            adjustment = create_account_adjustment(
                student=data["student"],
                course=data["course"],
                academic_year=data["academic_year"],
                semester=data["semester"],
                study_year=data["study_year"],
                amount=data["amount"],
                direction=data["direction"],
                recorded_by=request.user,
                reason=data["reason"],
                invoice=data["invoice"],
            )

            messages.success(
                request,
                f"Adjustment {adjustment.reference} recorded successfully.",
            )

            return redirect(
                "finance:student_account",
                student_id=adjustment.student_id,
            )

        except ValidationError as error:
            _finance_error(request, error)

    return render(
        request,
        "finance/adjustment_form.html",
        {"form": form},
    )


@student_required
def my_statement(request):
    student = _student_profile(request.user)

    transactions = FinancialTransaction.objects.filter(
        student=student,
    ).select_related(
        "invoice",
        "academic_year",
        "semester",
    ).order_by(
        "transaction_date",
        "id",
    )

    opening_balance, closing_balance, statement_rows = (
        _build_statement_rows(student, transactions)
    )

    invoices = FeeInvoice.objects.filter(
        student=student,
        status=FeeInvoice.Status.ISSUED,
    ).select_related(
        "fee_structure__course",
        "fee_structure__academic_year",
        "fee_structure__semester",
    )

    return render(
        request,
        "finance/student_fee_statement.html",
        {
            "student": student,
            "overall_balance": get_student_balance(student),
            "opening_balance": opening_balance,
            "closing_balance": closing_balance,
            "transactions": statement_rows,
            "invoices": _invoice_data(invoices),
        },
    )


@student_required
def student_pay_invoice(request, invoice_id):
    student = _student_profile(request.user)

    invoice = get_object_or_404(
        FeeInvoice.objects.select_related(
            "fee_structure__course",
            "fee_structure__academic_year",
            "fee_structure__semester",
        ),
        pk=invoice_id,
        student=student,
        status=FeeInvoice.Status.ISSUED,
    )

    form = PaymentForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        try:
            payment = simulate_student_payment(
                invoice_id=invoice.pk,
                student=student,
                amount=form.cleaned_data["amount"],
            )

            messages.success(
                request,
                f"Payment successful. Reference: {payment.payment_reference}",
            )

            return redirect("finance:my_statement")

        except ValidationError as error:
            _finance_error(request, error)

    return render(
        request,
        "finance/student_payment.html",
        {
            "invoice": invoice,
            "invoice_balance": get_invoice_balance(invoice),
            "form": form,
        },
    )


def _generate_statement_pdf(student):
    transactions = FinancialTransaction.objects.filter(
        student=student,
    ).select_related(
        "invoice",
        "academic_year",
        "semester",
    ).order_by(
        "transaction_date",
        "id",
    )

    buffer = BytesIO()

    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=12 * mm,
        leftMargin=12 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "UzimaTitle",
        parent=styles["Title"],
        alignment=TA_CENTER,
        textColor=colors.HexColor("#174ea6"),
        spaceAfter=8,
    )

    story = [
        Paragraph("UZIMA SCHOOL MANAGEMENT SYSTEM", title_style),
        Paragraph("STUDENT FEE STATEMENT", styles["Heading2"]),
        Spacer(1, 8),
        Paragraph(
            f"<b>Student:</b> {escape(student.user.get_full_name())}",
            styles["Normal"],
        ),
        Paragraph(
            f"<b>Admission number:</b> {escape(student.admission_number)}",
            styles["Normal"],
        ),
        Paragraph(
            f"<b>Email:</b> {escape(student.user.email or '')}",
            styles["Normal"],
        ),
        Spacer(1, 12),
    ]

    table_data = [[
        "Date",
        "Reference",
        "Description",
        "Debit (KES)",
        "Credit (KES)",
        "Balance (KES)",
    ]]

    running_balance = ZERO

    for item in transactions:
        if item.status == FinancialTransaction.Status.CONFIRMED:
            running_balance += item.debit - item.credit

        table_data.append([
            item.transaction_date.strftime("%d/%m/%Y"),
            item.reference,
            Paragraph(
                escape(item.description),
                styles["BodyText"],
            ),
            f"{item.debit:,.2f}" if item.status == FinancialTransaction.Status.CONFIRMED else "—",
            f"{item.credit:,.2f}" if item.status == FinancialTransaction.Status.CONFIRMED else "—",
            f"{running_balance:,.2f}",
        ])

    if not transactions.exists():
        table_data.append([
            "—", "—", "No transactions recorded", "—", "—", "0.00"
        ])

    statement_table = Table(
        table_data,
        repeatRows=1,
        colWidths=[
            19 * mm,
            27 * mm,
            55 * mm,
            25 * mm,
            25 * mm,
            27 * mm,
        ],
    )

    statement_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#174ea6")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#dce2ea")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (3, 1), (-1, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [
            colors.white,
            colors.HexColor("#f5f7fb"),
        ]),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
    ]))

    story.extend([
        statement_table,
        Spacer(1, 14),
        Paragraph(
            f"<b>Overall account balance: KES {get_student_balance(student):,.2f}</b>",
            styles["Heading3"],
        ),
        Spacer(1, 8),
        Paragraph(
            "A positive balance means the student owes the institution. "
            "A negative balance means the institution owes the student.",
            styles["BodyText"],
        ),
    ])

    document.build(story)

    buffer.seek(0)

    response = HttpResponse(
        buffer.getvalue(),
        content_type="application/pdf",
    )

    response["Content-Disposition"] = (
        f'attachment; filename="fee_statement_{student.admission_number}.pdf"'
    )

    return response


@finance_staff_required
def student_statement_pdf(request, student_id):
    student = get_object_or_404(Student, pk=student_id)
    return _generate_statement_pdf(student)


@student_required
def my_statement_pdf(request):
    student = _student_profile(request.user)
    return _generate_statement_pdf(student)
