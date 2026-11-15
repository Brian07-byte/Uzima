from collections import Counter
from decimal import Decimal

from django.db.models import Count, OuterRef, Q, Subquery, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from academics.models import AssessmentSubmission
from attendance.models import AttendanceRecord, AttendanceSession
from finance.models import FeeInvoice, FinancialTransaction
from finance.services.accounts import get_invoice_balance
from risk_predictions.models import RiskIntervention, RiskPrediction
from school.models import AcademicYear, Course, Semester
from students.models import Student, StudentEnrollment, UnitEnrollment
from teachers.models import TeachingAssignment, TeacherProfile


ZERO = Decimal("0.00")


def _money(value):
    return value or ZERO


def _profile_id(user, model, field="user_id"):
    return model.objects.filter(**{field: user.pk}).values_list("pk", flat=True).first()


def _teacher_offering_ids(user):
    teacher_id = _profile_id(user, TeacherProfile)
    if not teacher_id:
        return []
    return list(
        TeachingAssignment.objects.filter(teacher_id=teacher_id)
        .values_list("offering_id", flat=True)
    )


def _student_id(user):
    return _profile_id(user, Student)


def _apply_offering_filters(queryset, filters, prefix="offering__"):
    if filters.get("course"):
        queryset = queryset.filter(**{f"{prefix}course_id": filters["course"]})
    if filters.get("academic_year"):
        queryset = queryset.filter(**{f"{prefix}academic_year_id": filters["academic_year"]})
    if filters.get("semester"):
        queryset = queryset.filter(**{f"{prefix}semester_id": filters["semester"]})
    return queryset


def _student_scope(queryset, user):
    if user.role == "TEACHER" and not user.is_superuser:
        offering_ids = _teacher_offering_ids(user)
        student_ids = UnitEnrollment.objects.filter(
            offering_id__in=offering_ids
        ).values_list("student_id", flat=True)
        return queryset.filter(pk__in=student_ids).distinct()
    if user.role == "STUDENT":
        student_id = _student_id(user)
        return queryset.filter(pk=student_id) if student_id else queryset.none()
    return queryset


def _unit_scope(queryset, user):
    if user.role == "TEACHER" and not user.is_superuser:
        return queryset.filter(offering_id__in=_teacher_offering_ids(user))
    if user.role == "STUDENT":
        student_id = _student_id(user)
        return queryset.filter(student_id=student_id) if student_id else queryset.none()
    return queryset


def _report_students(user, filters):
    qs = Student.objects.select_related("user").prefetch_related(
        "enrollments__course", "enrollments__academic_year"
    )
    qs = _student_scope(qs, user)
    if filters.get("course"):
        qs = qs.filter(enrollments__course_id=filters["course"])
    if filters.get("academic_year"):
        qs = qs.filter(enrollments__academic_year_id=filters["academic_year"])
    if filters.get("status"):
        qs = qs.filter(enrollments__status=filters["status"])
    if filters.get("start_date"):
        qs = qs.filter(admission_date__gte=filters["start_date"])
    if filters.get("end_date"):
        qs = qs.filter(admission_date__lte=filters["end_date"])
    qs = qs.distinct()
    monthly_admissions = list(
        qs.annotate(month=TruncMonth("admission_date"))
        .values("month")
        .annotate(total=Count("pk", distinct=True))
        .order_by("month")
    )

    rows = []
    for student in qs:
        enrollments = student.enrollments.all()
        if filters.get("academic_year"):
            enrollments = enrollments.filter(academic_year_id=filters["academic_year"])
        if filters.get("course"):
            enrollments = enrollments.filter(course_id=filters["course"])
        if filters.get("status"):
            enrollments = enrollments.filter(status=filters["status"])
        latest = enrollments.order_by("-enrollment_date").first()
        rows.append([
            student.admission_number,
            student.user.get_full_name() or student.user.username,
            student.user.email,
            student.get_gender_display() if student.gender else "—",
            latest.course.code if latest else "—",
            latest.academic_year.name if latest else "—",
            latest.get_status_display() if latest else "No matching enrolment",
            student.admission_date,
        ])
    matching_enrollments = StudentEnrollment.objects.filter(
        student_id__in=qs.values("pk")
    )
    if filters.get("course"):
        matching_enrollments = matching_enrollments.filter(course_id=filters["course"])
    if filters.get("academic_year"):
        matching_enrollments = matching_enrollments.filter(academic_year_id=filters["academic_year"])
    if filters.get("status"):
        matching_enrollments = matching_enrollments.filter(status=filters["status"])

    return {
        "columns": ["Admission No.", "Student", "Email", "Gender", "Course", "Academic Year", "Enrolment Status", "Admission Date"],
        "rows": rows,
        "stats": [
            ("Students", len(rows)),
            ("Matching enrolments", matching_enrollments.count()),
            ("Courses represented", len({r[4] for r in rows if r[4] != "—"})),
        ],
        "chart": {
            "type": "line",
            "labels": [item["month"].strftime("%b %Y") for item in monthly_admissions],
            "values": [item["total"] for item in monthly_admissions],
            "title": "Student admissions over time",
            "secondary": {
                "type": "doughnut",
                "labels": ["Male", "Female", "Other / Not stated"],
                "values": [
                    qs.filter(gender="MALE").count(),
                    qs.filter(gender="FEMALE").count(),
                    qs.exclude(gender__in=["MALE", "FEMALE"]).count(),
                ],
                "title": "Student gender distribution",
            },
        },
    }


def _report_attendance(user, filters):
    enrollments = UnitEnrollment.objects.select_related(
        "student__user", "offering__course", "offering__course_unit",
        "offering__academic_year", "offering__semester"
    ).filter(status="ACTIVE")
    enrollments = _unit_scope(enrollments, user)
    enrollments = _apply_offering_filters(enrollments, filters)

    records = AttendanceRecord.objects.filter(
        unit_enrollment_id__in=enrollments.values("pk"),
        session__status=AttendanceSession.Status.COMPLETED,
    ).select_related("session")
    if filters.get("start_date"):
        records = records.filter(session__session_date__gte=filters["start_date"])
    if filters.get("end_date"):
        records = records.filter(session__session_date__lte=filters["end_date"])

    by_enrollment = {}
    totals = Counter()
    monthly = {}
    for record in records:
        by_enrollment.setdefault(record.unit_enrollment_id, []).append(record)
        totals[record.status] += 1
        month_key = record.session.session_date.strftime("%Y-%m")
        monthly.setdefault(month_key, Counter())[record.status] += 1

    rows = []
    for enrollment in enrollments:
        items = by_enrollment.get(enrollment.pk, [])
        present = sum(x.status == "PRESENT" for x in items)
        late = sum(x.status == "LATE" for x in items)
        absent = sum(x.status == "ABSENT" for x in items)
        excused = sum(x.status == "EXCUSED" for x in items)
        eligible = present + late + absent
        rate = round(((present + late) / eligible) * 100, 2) if eligible else None
        rows.append([
            enrollment.student.admission_number,
            enrollment.student.user.get_full_name() or enrollment.student.user.username,
            enrollment.offering.course.code,
            enrollment.offering.course_unit.code,
            enrollment.offering.course_unit.name,
            len(items), present, late, absent, excused,
            f"{rate:.2f}%" if rate is not None else "No data",
        ])

    valid = totals["PRESENT"] + totals["LATE"] + totals["ABSENT"]
    attended = totals["PRESENT"] + totals["LATE"]
    rate = round(attended / valid * 100, 2) if valid else None
    return {
        "columns": ["Admission No.", "Student", "Course", "Unit Code", "Unit", "Recorded", "Present", "Late", "Absent", "Excused", "Attendance Rate"],
        "rows": rows,
        "stats": [
            ("Student-unit records", len(rows)),
            ("Completed attendance records", sum(totals.values())),
            ("Overall attendance", f"{rate:.2f}%" if rate is not None else "No data"),
            ("Absent records", totals["ABSENT"]),
        ],
        "chart": {
            "type": "line",
            "labels": [timezone_label for timezone_label in sorted(monthly)],
            "values": [
                round(
                    (monthly[key]["PRESENT"] + monthly[key]["LATE"])
                    / max(
                        monthly[key]["PRESENT"] + monthly[key]["LATE"] + monthly[key]["ABSENT"],
                        1,
                    ) * 100,
                    2,
                )
                for key in sorted(monthly)
            ],
            "title": "Monthly attendance rate (%)",
            "secondary": {
                "type": "doughnut",
                "labels": ["Present", "Late", "Absent", "Excused"],
                "values": [totals["PRESENT"], totals["LATE"], totals["ABSENT"], totals["EXCUSED"]],
                "title": "Recorded attendance status",
            },
        },
    }


def _report_academics(user, filters):
    submissions = AssessmentSubmission.objects.select_related(
        "unit_enrollment__student__user",
        "unit_enrollment__offering__course",
        "unit_enrollment__offering__course_unit",
        "assessment__offering",
    ).filter(marks__isnull=False)
    if user.role == "TEACHER" and not user.is_superuser:
        submissions = submissions.filter(
            assessment__offering_id__in=_teacher_offering_ids(user)
        )
    elif user.role == "STUDENT":
        sid = _student_id(user)
        submissions = submissions.filter(unit_enrollment__student_id=sid) if sid else submissions.none()
    if filters.get("course"):
        submissions = submissions.filter(assessment__offering__course_id=filters["course"])
    if filters.get("academic_year"):
        submissions = submissions.filter(assessment__offering__academic_year_id=filters["academic_year"])
    if filters.get("semester"):
        submissions = submissions.filter(assessment__offering__semester_id=filters["semester"])
    if filters.get("start_date"):
        submissions = submissions.filter(marked_at__date__gte=filters["start_date"])
    if filters.get("end_date"):
        submissions = submissions.filter(marked_at__date__lte=filters["end_date"])

    rows = []
    distribution = Counter()
    total_awarded = Decimal("0.00")
    total_possible = Decimal("0.00")
    for item in submissions.order_by("-marked_at", "unit_enrollment__student__admission_number"):
        maximum = item.assessment.max_marks
        percent = float(item.marks / Decimal(str(maximum)) * 100)
        total_awarded += item.marks
        total_possible += Decimal(str(maximum))
        band = "Below 40%" if percent < 40 else "40–59%" if percent < 60 else "60–79%" if percent < 80 else "80–100%"
        distribution[band] += 1
        offering = item.assessment.offering
        rows.append([
            item.unit_enrollment.student.admission_number,
            item.unit_enrollment.student.user.get_full_name() or item.unit_enrollment.student.user.username,
            offering.course.code,
            offering.course_unit.code,
            item.assessment.get_assessment_type_display(),
            f"{item.marks:.2f}",
            f"{maximum:.0f}",
            f"{percent:.2f}%",
            item.marked_at.date() if item.marked_at else "—",
        ])
    average = round(float(total_awarded / total_possible * 100), 2) if total_possible else None
    return {
        "columns": ["Admission No.", "Student", "Course", "Unit", "Assessment", "Marks", "Maximum", "Percentage", "Marked Date"],
        "rows": rows,
        "stats": [
            ("Marked submissions", len(rows)),
            ("Average percentage", f"{average:.2f}%" if average is not None else "No data"),
            ("Students represented", len({r[0] for r in rows})),
        ],
        "chart": {
            "type": "bar",
            "labels": ["Below 40%", "40–59%", "60–79%", "80–100%"],
            "values": [distribution[x] for x in ["Below 40%", "40–59%", "60–79%", "80–100%"]],
            "title": "Marked assessment score distribution",
        },
    }


def _report_finance(user, filters):
    transactions = FinancialTransaction.objects.select_related(
        "student__user", "course", "academic_year", "semester"
    )
    if user.role == "STUDENT":
        sid = _student_id(user)
        transactions = transactions.filter(student_id=sid) if sid else transactions.none()
    if filters.get("course"):
        transactions = transactions.filter(course_id=filters["course"])
    if filters.get("academic_year"):
        transactions = transactions.filter(academic_year_id=filters["academic_year"])
    if filters.get("semester"):
        transactions = transactions.filter(semester_id=filters["semester"])
    if filters.get("start_date"):
        transactions = transactions.filter(transaction_date__date__gte=filters["start_date"])
    if filters.get("end_date"):
        transactions = transactions.filter(transaction_date__date__lte=filters["end_date"])

    confirmed = transactions.filter(status=FinancialTransaction.Status.CONFIRMED)
    sums = confirmed.aggregate(debits=Sum("debit"), credits=Sum("credit"))
    balance = _money(sums["debits"]) - _money(sums["credits"])

    # Reversed payments are not reported as collections.
    reversed_ids = FinancialTransaction.objects.filter(
        reversal_of__isnull=False
    ).values_list("reversal_of_id", flat=True)
    payment_qs = confirmed.filter(
        transaction_type=FinancialTransaction.TransactionType.PAYMENT
    ).exclude(pk__in=reversed_ids)
    collections = _money(payment_qs.aggregate(total=Sum("credit"))["total"])

    rows = []
    for tx in transactions.order_by("-transaction_date"):
        rows.append([
            tx.reference,
            tx.transaction_date.date(),
            tx.student.admission_number,
            tx.student.user.get_full_name() or tx.student.user.username,
            tx.get_transaction_type_display(),
            tx.get_status_display(),
            tx.get_payment_method_display() if tx.payment_method else "—",
            f"{tx.debit:,.2f}",
            f"{tx.credit:,.2f}",
            tx.course.code,
        ])

    invoices = FeeInvoice.objects.select_related("student", "fee_structure")
    if user.role == "STUDENT":
        sid = _student_id(user)
        invoices = invoices.filter(student_id=sid) if sid else invoices.none()
    if filters.get("course"):
        invoices = invoices.filter(fee_structure__course_id=filters["course"])
    if filters.get("academic_year"):
        invoices = invoices.filter(fee_structure__academic_year_id=filters["academic_year"])
    if filters.get("semester"):
        invoices = invoices.filter(fee_structure__semester_id=filters["semester"])
    if filters.get("start_date"):
        invoices = invoices.filter(issued_at__date__gte=filters["start_date"])
    if filters.get("end_date"):
        invoices = invoices.filter(issued_at__date__lte=filters["end_date"])

    outstanding = ZERO
    overdue = 0
    today = timezone.localdate()
    for invoice in invoices.exclude(status=FeeInvoice.Status.CANCELLED):
        due = get_invoice_balance(invoice)
        if due > ZERO:
            outstanding += due
            if invoice.due_date and invoice.due_date < today:
                overdue += 1

    status_counts = {
        status: transactions.filter(status=status).count()
        for status, _ in FinancialTransaction.Status.choices
    }
    method_counts = {
        label: confirmed.filter(payment_method=value).count()
        for value, label in FinancialTransaction.PaymentMethod.choices
    }
    return {
        "columns": ["Reference", "Date", "Admission No.", "Student", "Type", "Status", "Method", "Debit (KES)", "Credit (KES)", "Course"],
        "rows": rows,
        "stats": [
            ("Confirmed collections", f"KES {collections:,.2f}"),
            ("Outstanding invoices", f"KES {outstanding:,.2f}"),
            ("Net ledger movement", f"KES {balance:,.2f}"),
            ("Overdue invoices", overdue),
            ("Pending transactions", status_counts[FinancialTransaction.Status.PENDING]),
            ("Failed transactions", status_counts[FinancialTransaction.Status.FAILED]),
        ],
        "chart": {
            "type": "line",
            "labels": [
                item["month"].strftime("%b %Y")
                for item in payment_qs.annotate(month=TruncMonth("transaction_date"))
                .values("month").annotate(total=Sum("credit")).order_by("month")
            ],
            "values": [
                float(item["total"] or ZERO)
                for item in payment_qs.annotate(month=TruncMonth("transaction_date"))
                .values("month").annotate(total=Sum("credit")).order_by("month")
            ],
            "title": "Monthly confirmed payment collections (KES)",
            "secondary": {
                "type": "doughnut",
                "labels": list(method_counts.keys()),
                "values": list(method_counts.values()),
                "title": "Confirmed transactions by payment method",
            },
        },
    }


def _report_staff(user, filters):
    teachers = TeacherProfile.objects.select_related("user").annotate(
        assignment_count=Count("teaching_assignments", distinct=True)
    )
    if filters.get("status") == "ACTIVE":
        teachers = teachers.filter(is_active=True)
    elif filters.get("status") == "INACTIVE":
        teachers = teachers.filter(is_active=False)
    rows = [[
        t.employee_number,
        t.user.get_full_name() or t.user.username,
        t.user.email,
        t.qualification,
        t.specialization or "—",
        "Active" if t.is_active else "Inactive",
        t.assignment_count,
        t.date_joined,
    ] for t in teachers]
    return {
        "columns": ["Employee No.", "Teacher", "Email", "Qualification", "Specialization", "Status", "Teaching Assignments", "Date Joined"],
        "rows": rows,
        "stats": [
            ("Teachers", teachers.count()),
            ("Active teachers", teachers.filter(is_active=True).count()),
            ("Inactive teachers", teachers.filter(is_active=False).count()),
            ("Teaching assignments", TeachingAssignment.objects.count()),
        ],
        "chart": {
            "type": "doughnut",
            "labels": ["Active", "Inactive"],
            "values": [teachers.filter(is_active=True).count(), teachers.filter(is_active=False).count()],
            "title": "Teacher status",
        },
    }


def _report_risk(user, filters):
    enrollments = UnitEnrollment.objects.select_related(
        "student__user", "offering__course", "offering__course_unit"
    ).filter(status=UnitEnrollment.Status.ACTIVE)
    enrollments = _unit_scope(enrollments, user)
    enrollments = _apply_offering_filters(enrollments, filters)

    latest_prediction = RiskPrediction.objects.filter(
        unit_enrollment_id=OuterRef("pk")
    )
    if filters.get("start_date"):
        latest_prediction = latest_prediction.filter(
            generated_at__date__gte=filters["start_date"]
        )
    if filters.get("end_date"):
        latest_prediction = latest_prediction.filter(
            generated_at__date__lte=filters["end_date"]
        )
    latest_prediction = latest_prediction.order_by(
        "-generated_at", "-pk"
    ).values("pk")[:1]

    latest_ids = enrollments.order_by().annotate(
        latest_prediction_id=Subquery(latest_prediction)
    ).values_list("latest_prediction_id", flat=True)

    predictions = RiskPrediction.objects.filter(
        pk__in=latest_ids
    ).select_related(
        "unit_enrollment__student__user",
        "unit_enrollment__offering__course",
        "unit_enrollment__offering__course_unit",
    ).prefetch_related("interventions").order_by("-generated_at")

    counts = Counter()
    rows = []
    open_interventions = 0
    for prediction in predictions:
        counts[prediction.risk_level] += 1
        ue = prediction.unit_enrollment
        interventions = list(prediction.interventions.all())
        active_interventions = [
            item for item in interventions
            if item.status in {
                RiskIntervention.Status.OPEN,
                RiskIntervention.Status.IN_PROGRESS,
            }
        ]
        open_interventions += len(active_interventions)
        follow_ups = [
            item.follow_up_date for item in interventions
            if item.follow_up_date and item.status != RiskIntervention.Status.CANCELLED
        ]
        rows.append([
            ue.student.admission_number,
            ue.student.user.get_full_name() or ue.student.user.username,
            ue.offering.course.code,
            ue.offering.course_unit.code,
            prediction.get_risk_level_display(),
            f"{prediction.risk_probability:.2f}%" if prediction.risk_probability is not None else "—",
            prediction.get_prediction_method_display(),
            prediction.generated_at,
            len(active_interventions),
            min(follow_ups) if follow_ups else "—",
            prediction.recommendation or "—",
        ])
    labels = [label for _, label in RiskPrediction.RiskLevel.choices]
    values = [counts[value] for value, _ in RiskPrediction.RiskLevel.choices]
    return {
        "columns": ["Admission No.", "Student", "Course", "Unit", "Risk Level", "Failure Probability", "Method", "Generated", "Open Interventions", "Next Follow-up", "Recommendation"],
        "rows": rows,
        "stats": [
            ("Current unit predictions", len(rows)),
            ("High risk", counts["HIGH"]),
            ("Medium risk", counts["MEDIUM"]),
            ("Open interventions", open_interventions),
        ],
        "chart": {"type": "doughnut", "labels": labels, "values": values, "title": "Latest risk per unit enrolment"},
    }


def _report_institutional():
    students = Student.objects.count()
    active_enrollments = StudentEnrollment.objects.filter(status="ACTIVE").count()
    courses = Course.objects.filter(is_active=True).count()
    teachers = TeacherProfile.objects.filter(is_active=True).count()
    unit_enrollments = UnitEnrollment.objects.filter(status="ACTIVE").count()
    completed_sessions = AttendanceSession.objects.filter(
        status=AttendanceSession.Status.COMPLETED
    ).count()

    attendance_totals = AttendanceRecord.objects.filter(
        session__status=AttendanceSession.Status.COMPLETED
    ).aggregate(
        present=Count("pk", filter=Q(status="PRESENT")),
        late=Count("pk", filter=Q(status="LATE")),
        absent=Count("pk", filter=Q(status="ABSENT")),
    )
    eligible = (
        attendance_totals["present"]
        + attendance_totals["late"]
        + attendance_totals["absent"]
    )
    attendance_rate = (
        round((attendance_totals["present"] + attendance_totals["late"]) / eligible * 100, 2)
        if eligible else None
    )

    submissions = AssessmentSubmission.objects.filter(
        marks__isnull=False
    ).select_related("assessment")
    total_marks = Decimal("0.00")
    total_maximum = Decimal("0.00")
    for submission in submissions:
        total_marks += submission.marks
        total_maximum += Decimal(str(submission.assessment.max_marks))
    academic_average = (
        round(float(total_marks / total_maximum * 100), 2)
        if total_maximum else None
    )

    latest_prediction = RiskPrediction.objects.filter(
        unit_enrollment_id=OuterRef("pk")
    ).order_by("-generated_at", "-pk").values("pk")[:1]
    latest_ids = UnitEnrollment.objects.filter(
        status=UnitEnrollment.Status.ACTIVE
    ).order_by().annotate(
        latest_prediction_id=Subquery(latest_prediction)
    ).values_list("latest_prediction_id", flat=True)
    risk_counts = Counter(
        RiskPrediction.objects.filter(pk__in=latest_ids).values_list("risk_level", flat=True)
    )

    confirmed = FinancialTransaction.objects.filter(
        status=FinancialTransaction.Status.CONFIRMED
    )
    reversed_ids = FinancialTransaction.objects.filter(
        reversal_of__isnull=False
    ).values_list("reversal_of_id", flat=True)
    collections = confirmed.filter(
        transaction_type=FinancialTransaction.TransactionType.PAYMENT
    ).exclude(pk__in=reversed_ids).aggregate(total=Sum("credit"))["total"] or ZERO

    outstanding = ZERO
    for invoice in FeeInvoice.objects.exclude(status=FeeInvoice.Status.CANCELLED):
        balance = get_invoice_balance(invoice)
        if balance > ZERO:
            outstanding += balance

    rows = [
        ["Registered students", students],
        ["Active student enrolments", active_enrollments],
        ["Active courses", courses],
        ["Active teachers", teachers],
        ["Active unit enrolments", unit_enrollments],
        ["Completed attendance sessions", completed_sessions],
        ["Institutional attendance rate", f"{attendance_rate:.2f}%" if attendance_rate is not None else "No data"],
        ["Weighted marked assessment average", f"{academic_average:.2f}%" if academic_average is not None else "No data"],
        ["Latest high-risk unit enrolments", risk_counts["HIGH"]],
        ["Latest medium-risk unit enrolments", risk_counts["MEDIUM"]],
        ["Confirmed payment collections (KES)", f"{collections:,.2f}"],
        ["Outstanding invoice balances (KES)", f"{outstanding:,.2f}"],
    ]
    return {
        "columns": ["Institutional Indicator", "Current Value"],
        "rows": rows,
        "stats": [
            ("Registered students", students),
            ("Active enrolments", active_enrollments),
            ("Attendance rate", f"{attendance_rate:.2f}%" if attendance_rate is not None else "No data"),
            ("Academic average", f"{academic_average:.2f}%" if academic_average is not None else "No data"),
        ],
        "chart": {
            "type": "bar",
            "labels": ["Students", "Enrolments", "Courses", "Teachers", "Unit Enrolments"],
            "values": [students, active_enrollments, courses, teachers, unit_enrollments],
            "title": "Institutional population and activity",
            "secondary": {
                "type": "doughnut",
                "labels": ["Low", "Medium", "High", "Insufficient data"],
                "values": [
                    risk_counts["LOW"], risk_counts["MEDIUM"],
                    risk_counts["HIGH"], risk_counts["INSUFFICIENT"],
                ],
                "title": "Latest student risk distribution",
            },
        },
    }


REPORT_BUILDERS = {
    "students": _report_students,
    "attendance": _report_attendance,
    "academics": _report_academics,
    "finance": _report_finance,
    "staff": _report_staff,
    "risk": _report_risk,
    "institutional": lambda user, filters: _report_institutional(),
}


def build_report(category, user, filters):
    builder = REPORT_BUILDERS[category]
    return builder(user, filters)
