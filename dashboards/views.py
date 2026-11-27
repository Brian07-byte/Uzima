import calendar
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.db.models import Count, F, OuterRef, Q, Subquery, Sum
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone

from academics.models import Assessment, AssessmentSubmission
from academics.services import calculate_unit_grade
from attendance.models import AttendanceRecord, AttendanceSession
from finance.models import FeeInvoice, FinancialTransaction
from finance.services import get_invoice_balance, get_student_balance
from risk_predictions.models import RiskPrediction
from risk_predictions.services import (
    evaluate_pre_exam_risk as generate_unit_risk_prediction,
)
from school.models import AcademicYear, Course, CourseUnitOffering
from students.models import Student, StudentEnrollment, UnitEnrollment
from teachers.models import TeacherProfile, TeachingAssignment


ZERO = Decimal("0.00")


def _month_window(months=6):
    today = timezone.localdate()
    year, month = today.year, today.month
    result = []

    for offset in reversed(range(months)):
        current_month = month - offset
        current_year = year

        while current_month <= 0:
            current_month += 12
            current_year -= 1

        result.append((current_year, current_month))

    return result


def _monthly_student_admissions():
    window = _month_window(6)
    labels = [calendar.month_abbr[month] for _, month in window]
    values = []

    for year, month in window:
        values.append(
            Student.objects.filter(
                created_at__year=year,
                created_at__month=month,
            ).count()
        )

    return {"labels": labels, "values": values}


def _course_enrolment_distribution(academic_year):
    enrollments = StudentEnrollment.objects.filter(
        status=StudentEnrollment.Status.ACTIVE,
    )

    if academic_year:
        enrollments = enrollments.filter(academic_year=academic_year)

    rows = list(
        enrollments.values("course__name")
        .annotate(total=Count("student", distinct=True))
        .order_by("-total", "course__name")
    )

    labels = [row["course__name"] for row in rows[:7]]
    values = [row["total"] for row in rows[:7]]

    if len(rows) > 7:
        labels.append("Other courses")
        values.append(sum(row["total"] for row in rows[7:]))

    return {"labels": labels, "values": values}


def _attendance_distribution():
    records = AttendanceRecord.objects.filter(
        session__status=AttendanceSession.Status.COMPLETED,
    )

    totals = records.values("status").annotate(total=Count("id"))
    by_status = {row["status"]: row["total"] for row in totals}

    return {
        "labels": [
            label
            for value, label in AttendanceRecord.Status.choices
            if by_status.get(value, 0)
        ],
        "values": [
            by_status[value]
            for value, label in AttendanceRecord.Status.choices
            if by_status.get(value, 0)
        ],
    }


def _academic_performance():
    submissions = AssessmentSubmission.objects.filter(
        marks__isnull=False,
    ).select_related("assessment")

    total_awarded = ZERO
    total_possible = ZERO
    marked_count = submissions.count()

    for submission in submissions.iterator():
        total_awarded += submission.marks
        total_possible += Decimal(str(submission.assessment.max_marks))

    average = None

    if total_possible > 0:
        average = round(
            (total_awarded / total_possible) * Decimal("100"),
            1,
        )

    return {
        "average": average,
        "marked_submissions": marked_count,
        "total_awarded": total_awarded,
        "total_possible": total_possible,
    }


def _latest_risk_distribution():
    latest_prediction_id = (
        RiskPrediction.objects.filter(
            unit_enrollment_id=OuterRef("unit_enrollment_id"),
        )
        .order_by("-generated_at", "-pk")
        .values("pk")[:1]
    )

    latest_predictions = RiskPrediction.objects.filter(
        pk=Subquery(latest_prediction_id),
        unit_enrollment__status=UnitEnrollment.Status.ACTIVE,
        unit_enrollment__offering__is_active=True,
        unit_enrollment__student__enrollments__status=StudentEnrollment.Status.ACTIVE,
        unit_enrollment__student__enrollments__course_id=F(
            "unit_enrollment__offering__course_id"
        ),
        unit_enrollment__student__enrollments__academic_year_id=F(
            "unit_enrollment__offering__academic_year_id"
        ),
        unit_enrollment__student__enrollments__study_year=F(
            "unit_enrollment__offering__study_year"
        ),
    )

    counts = latest_predictions.values("risk_level").annotate(
        total=Count("pk")
    )

    by_level = {row["risk_level"]: row["total"] for row in counts}

    levels = [
        (RiskPrediction.RiskLevel.HIGH, "High"),
        (RiskPrediction.RiskLevel.MEDIUM, "Moderate"),
        (RiskPrediction.RiskLevel.LOW, "Low"),
        (RiskPrediction.RiskLevel.INSUFFICIENT, "Insufficient data"),
    ]

    return {
        "labels": [label for value, label in levels if by_level.get(value, 0)],
        "values": [
            by_level[value] for value, label in levels if by_level.get(value, 0)
        ],
        "high": by_level.get(RiskPrediction.RiskLevel.HIGH, 0),
        "medium": by_level.get(RiskPrediction.RiskLevel.MEDIUM, 0),
        "low": by_level.get(RiskPrediction.RiskLevel.LOW, 0),
        "insufficient": by_level.get(
            RiskPrediction.RiskLevel.INSUFFICIENT, 0
        ),
        "total": sum(by_level.values()),
    }


def _finance_summary():
    confirmed = FinancialTransaction.objects.filter(
        status=FinancialTransaction.Status.CONFIRMED,
    )

    totals = confirmed.aggregate(
        debit_total=Sum("debit"),
        credit_total=Sum("credit"),
    )

    payment_total = (
        confirmed.filter(
            transaction_type=FinancialTransaction.TransactionType.PAYMENT,
            reversals__isnull=True,
        ).aggregate(total=Sum("credit"))["total"]
        or ZERO
    )

    debits = totals["debit_total"] or ZERO
    credits = totals["credit_total"] or ZERO

    return {
        "debits": debits,
        "credits": credits,
        "net_balance": debits - credits,
        "payments": payment_total,
    }


def _monthly_collections():
    window = _month_window(6)
    labels = [calendar.month_abbr[month] for _, month in window]
    values = []

    for year, month in window:
        total = (
            FinancialTransaction.objects.filter(
                status=FinancialTransaction.Status.CONFIRMED,
                transaction_type=FinancialTransaction.TransactionType.PAYMENT,
                reversals__isnull=True,
                transaction_date__year=year,
                transaction_date__month=month,
            ).aggregate(total=Sum("credit"))["total"]
            or ZERO
        )

        values.append(float(total))

    return {"labels": labels, "values": values}


def _admin_dashboard_context(user):
    current_year = AcademicYear.objects.filter(is_current=True).first()

    active_enrollments = StudentEnrollment.objects.filter(
        status=StudentEnrollment.Status.ACTIVE,
    )

    if current_year:
        active_enrollments = active_enrollments.filter(
            academic_year=current_year
        )

    attendance_records = AttendanceRecord.objects.filter(
        session__status=AttendanceSession.Status.COMPLETED,
    )

    attendance_totals = attendance_records.aggregate(
        present=Count(
            "id",
            filter=Q(status=AttendanceRecord.Status.PRESENT),
        ),
        late=Count(
            "id",
            filter=Q(status=AttendanceRecord.Status.LATE),
        ),
        absent=Count(
            "id",
            filter=Q(status=AttendanceRecord.Status.ABSENT),
        ),
    )

    eligible = (
        attendance_totals["present"]
        + attendance_totals["late"]
        + attendance_totals["absent"]
    )

    attendance_rate = None

    if eligible:
        attendance_rate = round(
            (attendance_totals["present"] + attendance_totals["late"])
            * 100
            / eligible,
            1,
        )

    finance = _finance_summary()
    academic = _academic_performance()
    risk = _latest_risk_distribution()

    return {
        "role": "ADMIN",
        "user": user,
        "current_academic_year": current_year,
        "total_students": Student.objects.count(),
        "active_student_enrollments": active_enrollments.count(),
        "total_teachers": TeacherProfile.objects.count(),
        "active_teachers": TeacherProfile.objects.filter(
            is_active=True
        ).count(),
        "total_courses": Course.objects.count(),
        "active_courses": Course.objects.filter(is_active=True).count(),
        "active_offerings": CourseUnitOffering.objects.filter(
            is_active=True
        ).count(),
        "total_assignments": TeachingAssignment.objects.count(),
        "attendance_rate": attendance_rate,
        "attendance_record_count": eligible,
        "academic_average": academic["average"],
        "marked_submission_count": academic["marked_submissions"],
        "finance": finance,
        "risk": risk,
        "admission_chart": _monthly_student_admissions(),
        "course_chart": _course_enrolment_distribution(current_year),
        "attendance_chart": _attendance_distribution(),
        "collection_chart": _monthly_collections(),
        "risk_chart": {
            "labels": risk["labels"],
            "values": risk["values"],
        },
        "recent_assignments": TeachingAssignment.objects.select_related(
            "teacher__user",
            "offering__course",
            "offering__course_unit",
            "offering__academic_year",
            "offering__semester",
        ).order_by("-assigned_at")[:6],
        "recent_students": Student.objects.select_related(
            "user"
        ).order_by("-created_at")[:6],
    }


def _teacher_dashboard_context(user):
    teacher = TeacherProfile.objects.filter(
        user=user,
        is_active=True,
    ).first()

    if not teacher:
        return {
            "role": "TEACHER",
            "teacher": None,
            "teacher_assignments": [],
            "total_assigned_units": 0,
            "total_assigned_courses": 0,
            "total_unit_students": 0,
            "attendance_rate": None,
            "attendance_chart": {"labels": [], "values": []},
            "risk_chart": {"labels": [], "values": []},
            "performance_chart": {"labels": [], "values": []},
            "pending_marking": 0,
            "upcoming_assessments": [],
            "recent_sessions": [],
            "unit_attendance": [],
            "risk_high": 0,
            "risk_total": 0,
        }

    assignments = (
        TeachingAssignment.objects.filter(
            teacher=teacher,
            offering__is_active=True,
        )
        .select_related(
            "offering__course",
            "offering__course_unit",
            "offering__academic_year",
            "offering__semester",
        )
        .annotate(
            enrolled_count=Count(
                "offering__student_enrollments",
                filter=Q(
                    offering__student_enrollments__status=UnitEnrollment.Status.ACTIVE
                ),
                distinct=True,
            )
        )
        .order_by(
            "offering__course__name",
            "offering__course_unit__name",
        )
    )

    offering_ids = list(assignments.values_list("offering_id", flat=True))

    active_unit_enrollments = UnitEnrollment.objects.filter(
        offering_id__in=offering_ids,
        status=UnitEnrollment.Status.ACTIVE,
        offering__is_active=True,
    )

    sessions = AttendanceSession.objects.filter(
        offering_id__in=offering_ids,
        status=AttendanceSession.Status.COMPLETED,
    )

    records = AttendanceRecord.objects.filter(
        session__in=sessions,
        unit_enrollment__in=active_unit_enrollments,
    )

    attendance_counts = records.aggregate(
        present=Count(
            "id",
            filter=Q(status=AttendanceRecord.Status.PRESENT),
        ),
        late=Count(
            "id",
            filter=Q(status=AttendanceRecord.Status.LATE),
        ),
        absent=Count(
            "id",
            filter=Q(status=AttendanceRecord.Status.ABSENT),
        ),
        excused=Count(
            "id",
            filter=Q(status=AttendanceRecord.Status.EXCUSED),
        ),
    )

    denominator = (
        attendance_counts["present"]
        + attendance_counts["late"]
        + attendance_counts["absent"]
    )

    attendance_rate = (
        round(
            (attendance_counts["present"] + attendance_counts["late"])
            * 100
            / denominator,
            1,
        )
        if denominator
        else None
    )

    attendance_rows = records.values("status").annotate(total=Count("id"))
    attendance_map = {row["status"]: row["total"] for row in attendance_rows}

    attendance_chart = {
        "labels": [
            label
            for value, label in AttendanceRecord.Status.choices
            if attendance_map.get(value, 0)
        ],
        "values": [
            attendance_map[value]
            for value, label in AttendanceRecord.Status.choices
            if attendance_map.get(value, 0)
        ],
    }

    submissions = AssessmentSubmission.objects.filter(
        assessment__offering_id__in=offering_ids,
        assessment__is_published=True,
        submitted_at__isnull=False,
    )

    pending_marking = submissions.filter(marks__isnull=True).count()

    marked = submissions.filter(marks__isnull=False).select_related(
        "assessment"
    )

    awarded = ZERO
    possible = ZERO

    for submission in marked.iterator():
        awarded += submission.marks
        possible += Decimal(str(submission.assessment.max_marks))

    performance_average = (
        round(float(awarded / possible * 100), 1) if possible else None
    )

    latest_prediction = (
        RiskPrediction.objects.filter(
            unit_enrollment_id=OuterRef("unit_enrollment_id"),
        )
        .order_by("-generated_at", "-pk")
        .values("pk")[:1]
    )

    current_risks = RiskPrediction.objects.filter(
        pk=Subquery(latest_prediction),
        unit_enrollment__in=active_unit_enrollments,
    )

    risk_counts = current_risks.values("risk_level").annotate(
        total=Count("pk")
    )

    risk_map = {row["risk_level"]: row["total"] for row in risk_counts}

    risk_levels = [
        (RiskPrediction.RiskLevel.HIGH, "High"),
        (RiskPrediction.RiskLevel.MEDIUM, "Moderate"),
        (RiskPrediction.RiskLevel.LOW, "Low"),
        (RiskPrediction.RiskLevel.INSUFFICIENT, "Insufficient data"),
    ]

    unit_attendance = []

    for assignment in assignments:
        unit_records = records.filter(session__offering=assignment.offering)

        counts = unit_records.aggregate(
            present=Count(
                "id",
                filter=Q(status=AttendanceRecord.Status.PRESENT),
            ),
            late=Count(
                "id",
                filter=Q(status=AttendanceRecord.Status.LATE),
            ),
            absent=Count(
                "id",
                filter=Q(status=AttendanceRecord.Status.ABSENT),
            ),
        )

        unit_total = counts["present"] + counts["late"] + counts["absent"]

        rate = (
            round(
                (counts["present"] + counts["late"]) * 100 / unit_total,
                1,
            )
            if unit_total
            else None
        )

        unit_attendance.append({
            "assignment": assignment,
            "rate": rate,
            "records": unit_total,
        })

    upcoming_assessments = (
        Assessment.objects.filter(
            offering_id__in=offering_ids,
            is_published=True,
            due_date__gte=timezone.now(),
        )
        .select_related(
            "offering__course",
            "offering__course_unit",
        )
        .order_by("due_date")[:6]
    )

    return {
        "role": "TEACHER",
        "teacher": teacher,
        "teacher_assignments": assignments,
        "total_assigned_units": assignments.count(),
        "total_assigned_courses": assignments.values(
            "offering__course_id"
        ).distinct().count(),
        "total_unit_students": active_unit_enrollments.values(
            "student_id"
        ).distinct().count(),
        "attendance_rate": attendance_rate,
        "attendance_chart": attendance_chart,
        "risk_chart": {
            "labels": [
                label for value, label in risk_levels if risk_map.get(value, 0)
            ],
            "values": [
                risk_map[value]
                for value, label in risk_levels
                if risk_map.get(value, 0)
            ],
        },
        "risk_high": risk_map.get(RiskPrediction.RiskLevel.HIGH, 0),
        "risk_total": sum(risk_map.values()),
        "pending_marking": pending_marking,
        "marked_submission_count": marked.count(),
        "performance_average": performance_average,
        "performance_chart": {
            "labels": ["Marked", "Awaiting marking"],
            "values": [marked.count(), pending_marking],
        },
        "upcoming_assessments": upcoming_assessments,
        "recent_sessions": sessions.select_related(
            "offering__course",
            "offering__course_unit",
        ).order_by("-session_date", "-lesson_number")[:6],
        "unit_attendance": unit_attendance,
    }


def _get_student_units(student):
    return (
        UnitEnrollment.objects.filter(
            student=student,
            status=UnitEnrollment.Status.ACTIVE,
            offering__is_active=True,
        )
        .select_related(
            "offering__course",
            "offering__course_unit",
            "offering__academic_year",
            "offering__semester",
        )
        .prefetch_related("offering__teaching_assignments__teacher__user")
        .order_by(
            "offering__course__name",
            "offering__course_unit__name",
        )
    )


def _get_latest_student_predictions(student_units):
    unit_ids = list(student_units.values_list("pk", flat=True))

    latest_prediction_id = (
        RiskPrediction.objects.filter(
            unit_enrollment_id=OuterRef("unit_enrollment_id"),
        )
        .order_by("-generated_at", "-pk")
        .values("pk")[:1]
    )

    return list(
        RiskPrediction.objects.filter(
            pk=Subquery(latest_prediction_id),
            unit_enrollment_id__in=unit_ids,
        )
        .select_related(
            "unit_enrollment__offering__course_unit",
            "unit_enrollment__offering__course",
        )
        .order_by("unit_enrollment__offering__course_unit__name")
    )


def _risk_signature(predictions):
    """
    Changes when the latest prediction for any active unit changes.
    """
    return "|".join(
        f"{prediction.pk}:{prediction.generated_at.isoformat()}"
        for prediction in predictions
    )


def _student_risk_feed(user):
    """
    Refreshes and returns only the logged-in student's own risk data.
    Used by the dashboard's periodic polling request.
    """
    student = Student.objects.filter(user=user).first()

    if not student:
        return JsonResponse(
            {"error": "Student profile not found."},
            status=404,
        )

    student_units = _get_student_units(student)

    for enrollment in student_units:
        generate_unit_risk_prediction(enrollment)

    predictions = _get_latest_student_predictions(student_units)

    return JsonResponse({
        "signature": _risk_signature(predictions),
        "count": len(predictions),
    })


def _student_dashboard_context(user):
    student = Student.objects.select_related("user").filter(user=user).first()

    if not student:
        return {
            "role": "STUDENT",
            "student": None,
            "student_units": [],
            "total_enrolled_units": 0,
            "attendance_rate": None,
            "attendance_chart": {"labels": [], "values": []},
            "performance_chart": {"labels": [], "values": []},
            "unit_results": [],
            "final_average": None,
            "risk": {
                "high": 0,
                "medium": 0,
                "low": 0,
                "insufficient": 0,
                "total": 0,
                "chart": {"labels": [], "values": []},
            },
            "student_risk_predictions": [],
            "risk_signature": "",
            "overall_balance": ZERO,
            "recent_transactions": [],
            "invoice_balance": ZERO,
            "active_course_enrollment": None,
        }

    student_units = _get_student_units(student)
    unit_ids = list(student_units.values_list("pk", flat=True))

    for enrollment in student_units:
        generate_unit_risk_prediction(enrollment)

    attendance_records = AttendanceRecord.objects.filter(
        unit_enrollment_id__in=unit_ids,
        session__status=AttendanceSession.Status.COMPLETED,
    )

    attendance_counts = attendance_records.values("status").annotate(
        total=Count("id")
    )

    attendance_map = {
        row["status"]: row["total"] for row in attendance_counts
    }

    denominator = sum(
        attendance_map.get(status, 0)
        for status in (
            AttendanceRecord.Status.PRESENT,
            AttendanceRecord.Status.LATE,
            AttendanceRecord.Status.ABSENT,
        )
    )

    attendance_rate = (
        round(
            (
                attendance_map.get(AttendanceRecord.Status.PRESENT, 0)
                + attendance_map.get(AttendanceRecord.Status.LATE, 0)
            )
            * 100
            / denominator,
            1,
        )
        if denominator
        else None
    )

    attendance_chart = {
        "labels": [
            label
            for value, label in AttendanceRecord.Status.choices
            if attendance_map.get(value, 0)
        ],
        "values": [
            attendance_map[value]
            for value, label in AttendanceRecord.Status.choices
            if attendance_map.get(value, 0)
        ],
    }

    unit_results = []

    for enrollment in student_units:
        result = calculate_unit_grade(enrollment)
        unit_results.append({
            "enrollment": enrollment,
            **result,
        })

    final_results = [item for item in unit_results if item["is_final"]]

    final_average = (
        round(
            sum(float(item["percentage"]) for item in final_results)
            / len(final_results),
            1,
        )
        if final_results
        else None
    )

    performance_chart = {
        "labels": [
            item["enrollment"].offering.course_unit.code
            or item["enrollment"].offering.course_unit.name
            for item in final_results
        ],
        "values": [float(item["percentage"]) for item in final_results],
    }

    risk_predictions = _get_latest_student_predictions(student_units)
    risk_levels = [prediction.risk_level for prediction in risk_predictions]

    risk = {
        "high": risk_levels.count(RiskPrediction.RiskLevel.HIGH),
        "medium": risk_levels.count(RiskPrediction.RiskLevel.MEDIUM),
        "low": risk_levels.count(RiskPrediction.RiskLevel.LOW),
        "insufficient": risk_levels.count(
            RiskPrediction.RiskLevel.INSUFFICIENT
        ),
        "total": len(risk_levels),
    }

    risk["chart"] = {
        "labels": [
            "High",
            "Moderate",
            "Low",
            "Insufficient data",
        ],
        "values": [
            risk["high"],
            risk["medium"],
            risk["low"],
            risk["insufficient"],
        ],
    }

    student_risk_predictions = []

    for prediction in risk_predictions:
        snapshot = prediction.feature_snapshot or {}
        readiness = snapshot.get("exam_readiness") or {}

        student_risk_predictions.append({
            "enrollment": prediction.unit_enrollment,
            "prediction": prediction,
            "readiness": readiness,
            "factors": prediction.contributing_factors or [],
            "recommendation": prediction.recommendation,
            "has_readiness": bool(readiness),
        })

    invoices = FeeInvoice.objects.filter(
        student=student,
        status=FeeInvoice.Status.ISSUED,
    )

    invoice_balances = [get_invoice_balance(invoice) for invoice in invoices]

    invoice_balance = sum(
        (max(balance, ZERO) for balance in invoice_balances),
        ZERO,
    )

    recent_transactions = FinancialTransaction.objects.filter(
        student=student,
        status=FinancialTransaction.Status.CONFIRMED,
    ).order_by("-transaction_date")[:5]

    active_course_enrollment = (
        StudentEnrollment.objects.filter(
            student=student,
            status=StudentEnrollment.Status.ACTIVE,
        )
        .select_related(
            "course",
            "academic_year",
        )
        .order_by("-academic_year__start_date")
        .first()
    )

    return {
        "role": "STUDENT",
        "student": student,
        "student_units": student_units,
        "total_enrolled_units": student_units.count(),
        "active_course_enrollment": active_course_enrollment,
        "attendance_rate": attendance_rate,
        "attendance_chart": attendance_chart,
        "unit_results": unit_results,
        "final_average": final_average,
        "performance_chart": performance_chart,
        "risk": risk,
        "student_risk_predictions": student_risk_predictions,
        "risk_signature": _risk_signature(risk_predictions),
        "overall_balance": get_student_balance(student),
        "invoice_balance": invoice_balance,
        "recent_transactions": recent_transactions,
    }


@login_required
def home(request):
    user = request.user
    role = "ADMIN" if user.is_superuser else user.role

    if request.GET.get("risk_feed") == "1":
        if role != "STUDENT":
            return JsonResponse(
                {"error": "This endpoint is only available to students."},
                status=403,
            )

        return _student_risk_feed(user)

    if role == "ADMIN":
        return render(
            request,
            "dashboards/admin_dashboard.html",
            _admin_dashboard_context(user),
        )

    if role == "TEACHER":
        context = _teacher_dashboard_context(user)
        context["user"] = user

        return render(
            request,
            "dashboards/teacher_dashboard.html",
            context,
        )

    if role == "STUDENT":
        context = _student_dashboard_context(user)
        context["user"] = user

        return render(
            request,
            "dashboards/student_dashboard.html",
            context,
        )

    if role == "FINANCE":
        return redirect("finance:dashboard")

    return render(
        request,
        "dashboards/dashboard.html",
        {
            "role": role,
            "user": user,
        },
    )