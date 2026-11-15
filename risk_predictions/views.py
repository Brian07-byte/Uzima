from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from school.models import (
    AcademicYear,
    Course,
    CourseUnitOffering,
    Semester,
)
from students.models import Student, UnitEnrollment
from teachers.models import TeacherProfile, TeachingAssignment

from .models import RiskIntervention, RiskPrediction
from .services.prediction_engine import (
    generate_offering_risk_predictions,
    generate_unit_risk_prediction,
)


# ==========================================================
# ROLE AND PERMISSION HELPERS
# ==========================================================

def _get_role(user):
    if user.is_superuser:
        return "ADMIN"

    return user.role


def _require_role(user, allowed_roles):
    if _get_role(user) not in allowed_roles:
        raise PermissionDenied


def _get_teacher_offerings(user):
    teacher = TeacherProfile.objects.filter(
        user=user,
        is_active=True,
    ).first()

    if not teacher:
        return teacher, CourseUnitOffering.objects.none()

    offerings = CourseUnitOffering.objects.filter(
        teaching_assignments__teacher=teacher,
        is_active=True,
    ).select_related(
        "course",
        "course_unit",
        "academic_year",
        "semester",
    ).distinct()

    return teacher, offerings


# ==========================================================
# AUTOMATIC PREDICTION REFRESH
# ==========================================================

def _refresh_enrollment_predictions(enrollments):
    """
    Generate or refresh predictions for the supplied active
    unit enrollments.

    The prediction engine handles duplicate snapshots, so
    unchanged student records do not create unnecessary
    prediction history entries.
    """
    for enrollment in enrollments:
        generate_unit_risk_prediction(enrollment)


# ==========================================================
# PREDICTION RETRIEVAL
# ==========================================================

def _attach_exam_readiness(prediction):
    """
    Attach exam-readiness information from the saved feature
    snapshot to the prediction object for template access.

    Supports both top-level and academics-nested snapshots.
    """
    snapshot = prediction.feature_snapshot or {}

    academics = snapshot.get("academics", {})

    if not isinstance(academics, dict):
        academics = {}

    readiness = (
        snapshot.get("exam_readiness")
        or academics.get("exam_readiness")
        or academics.get("exam_readiness_summary")
        or {}
    )

    if not isinstance(readiness, dict):
        readiness = {}

    prediction.exam_readiness = readiness

    return prediction


def _latest_prediction_map(enrollments):
    """
    Return only the latest prediction for each unit enrollment.

    Older predictions remain available as history but are not
    counted as separate current risk assessments.
    """
    enrollment_ids = [
        enrollment.pk
        for enrollment in enrollments
    ]

    if not enrollment_ids:
        return {}

    predictions = RiskPrediction.objects.filter(
        unit_enrollment_id__in=enrollment_ids,
    ).select_related(
        "unit_enrollment__student__user",
        "unit_enrollment__offering__course",
        "unit_enrollment__offering__course_unit",
        "unit_enrollment__offering__academic_year",
        "unit_enrollment__offering__semester",
        "model_version",
    ).order_by(
        "unit_enrollment_id",
        "-generated_at",
        "-pk",
    )

    latest = {}

    for prediction in predictions:
        enrollment_id = prediction.unit_enrollment_id

        if enrollment_id not in latest:
            latest[enrollment_id] = _attach_exam_readiness(
                prediction
            )

    return latest


# ==========================================================
# RISK SUMMARY
# ==========================================================

def _build_risk_summary(enrollments):
    """
    Build risk statistics using one latest prediction per
    active unit enrollment.
    """
    latest = _latest_prediction_map(enrollments)

    summary = {
        "total_units": len(enrollments),
        "assessed_units": 0,
        "unassessed_units": 0,
        "low": 0,
        "medium": 0,
        "high": 0,
        "insufficient": 0,
        "predictions": [],
    }

    for enrollment in enrollments:
        prediction = latest.get(enrollment.pk)

        if not prediction:
            summary["unassessed_units"] += 1
            continue

        summary["assessed_units"] += 1

        level = prediction.risk_level.lower()

        if level in (
            "low",
            "medium",
            "high",
            "insufficient",
        ):
            summary[level] += 1

        summary["predictions"].append(prediction)

    summary["chart_labels"] = [
        "Low risk",
        "Medium risk",
        "High risk",
        "Insufficient data",
        "Not assessed",
    ]

    summary["chart_values"] = [
        summary["low"],
        summary["medium"],
        summary["high"],
        summary["insufficient"],
        summary["unassessed_units"],
    ]

    return summary


# ==========================================================
# STUDENT ACADEMIC SUMMARY
# ==========================================================

def _build_academic_summary(enrollments, latest_predictions):
    """
    Calculate finalized academic performance using credit-hour
    weighting.

    Incomplete unit results remain provisional and are excluded
    from the overall finalized academic percentage.
    """
    weighted_total = 0
    total_finalized_credits = 0

    provisional_units = []
    finalized_units = []

    for enrollment in enrollments:
        prediction = latest_predictions.get(enrollment.pk)

        if not prediction:
            continue

        features = prediction.feature_snapshot or {}
        academics = features.get("academics", {})

        if not isinstance(academics, dict):
            academics = {}

        marks_earned = academics.get("marks_earned", 0) or 0
        is_final = academics.get("is_final_result", False)

        credit_hours = (
            enrollment.offering.course_unit.credit_hours or 0
        )

        unit_data = {
            "enrollment": enrollment,
            "prediction": prediction,
            "marks_earned": marks_earned,
            "credit_hours": credit_hours,
            "is_final": is_final,
        }

        if is_final:
            weighted_total += (
                float(marks_earned) * credit_hours
            )

            total_finalized_credits += credit_hours
            finalized_units.append(unit_data)

        else:
            provisional_units.append(unit_data)

    overall_percentage = None

    if total_finalized_credits:
        overall_percentage = (
            weighted_total / total_finalized_credits
        )

    return {
        "overall_percentage": overall_percentage,
        "finalized_unit_count": len(finalized_units),
        "provisional_unit_count": len(provisional_units),
        "finalized_units": finalized_units,
        "provisional_units": provisional_units,
    }


# ==========================================================
# ADMIN RISK DASHBOARD
# ==========================================================

@login_required
def admin_dashboard(request):
    _require_role(request.user, ["ADMIN"])

    enrollments_queryset = UnitEnrollment.objects.filter(
        status=UnitEnrollment.Status.ACTIVE,
        offering__is_active=True,
    ).select_related(
        "student__user",
        "offering__course",
        "offering__course_unit",
        "offering__academic_year",
        "offering__semester",
    )

    # Dashboard filters
    course_id = request.GET.get("course", "").strip()
    year_id = request.GET.get("year", "").strip()
    semester_id = request.GET.get("semester", "").strip()
    offering_id = request.GET.get("unit", "").strip()

    if course_id:
        enrollments_queryset = enrollments_queryset.filter(
            offering__course_id=course_id
        )

    if year_id:
        enrollments_queryset = enrollments_queryset.filter(
            offering__academic_year_id=year_id
        )

    if semester_id:
        enrollments_queryset = enrollments_queryset.filter(
            offering__semester_id=semester_id
        )

    if offering_id:
        enrollments_queryset = enrollments_queryset.filter(
            offering_id=offering_id
        )

    enrollments = list(enrollments_queryset)

    # Refresh predictions for the currently selected records.
    _refresh_enrollment_predictions(enrollments)

    # Build the dashboard from the latest predictions.
    summary = _build_risk_summary(enrollments)

    latest = _latest_prediction_map(enrollments)

    context = {
        "summary": summary,
        "enrollments": enrollments,
        "latest_predictions": latest,

        "courses": Course.objects.all().order_by("code"),

        "academic_years": AcademicYear.objects.all().order_by(
            "-name"
        ),

        "semesters": Semester.objects.all().order_by(
            "name"
        ),

        "offerings": CourseUnitOffering.objects.filter(
            is_active=True,
        ).select_related(
            "course",
            "course_unit",
            "academic_year",
            "semester",
        ).order_by(
            "course__code",
            "course_unit__code",
        ),

        "selected_course": course_id,
        "selected_year": year_id,
        "selected_semester": semester_id,
        "selected_unit": offering_id,
    }

    return render(
        request,
        "risk_predictions/admin_dashboard.html",
        context,
    )


# ==========================================================
# TEACHER RISK DASHBOARD
# ==========================================================

@login_required
def teacher_dashboard(request):
    _require_role(request.user, ["TEACHER", "ADMIN"])

    if _get_role(request.user) == "ADMIN":
        return redirect("risk_predictions:admin_dashboard")

    teacher, offerings = _get_teacher_offerings(
        request.user
    )

    if not teacher:
        return render(
            request,
            "risk_predictions/teacher_dashboard.html",
            {
                "teacher": None,
                "summary": None,
                "enrollments": [],
                "offerings": [],
            },
        )

    enrollments = list(
        UnitEnrollment.objects.filter(
            offering__in=offerings,
            status=UnitEnrollment.Status.ACTIVE,
            offering__is_active=True,
        ).select_related(
            "student__user",
            "offering__course",
            "offering__course_unit",
            "offering__academic_year",
            "offering__semester",
        ).order_by(
            "offering__course_unit__code",
            "student__admission_number",
        )
    )

    # Refresh only enrollments belonging to the teacher's
    # currently assigned active offerings.
    _refresh_enrollment_predictions(enrollments)

    summary = _build_risk_summary(enrollments)

    latest = _latest_prediction_map(enrollments)

    return render(
        request,
        "risk_predictions/teacher_dashboard.html",
        {
            "teacher": teacher,
            "offerings": offerings,
            "enrollments": enrollments,
            "summary": summary,
            "latest_predictions": latest,
        },
    )


# ==========================================================
# STUDENT RISK DASHBOARD
# ==========================================================

@login_required
def student_dashboard(request):
    _require_role(request.user, ["STUDENT"])

    student = Student.objects.filter(
        user=request.user
    ).select_related(
        "user"
    ).first()

    if not student:
        raise PermissionDenied

    enrollments = list(
        UnitEnrollment.objects.filter(
            student=student,
            status=UnitEnrollment.Status.ACTIVE,
            offering__is_active=True,
        ).select_related(
            "offering__course",
            "offering__course_unit",
            "offering__academic_year",
            "offering__semester",
        ).order_by(
            "offering__course_unit__code"
        )
    )

    # Refresh only this student's active unit enrollments.
    _refresh_enrollment_predictions(enrollments)

    latest = _latest_prediction_map(enrollments)

    risk_summary = _build_risk_summary(enrollments)

    academic_summary = _build_academic_summary(
        enrollments,
        latest,
    )

    recommendations = []

    for prediction in latest.values():
        if prediction.recommendation:
            recommendations.append({
                "prediction": prediction,
                "recommendation": prediction.recommendation,
                "factors": (
                    prediction.contributing_factors or []
                ),
                "exam_readiness": (
                    prediction.exam_readiness or {}
                ),
            })

    return render(
        request,
        "risk_predictions/student_dashboard.html",
        {
            "student": student,
            "enrollments": enrollments,
            "latest_predictions": latest,
            "risk_summary": risk_summary,
            "academic_summary": academic_summary,
            "recommendations": recommendations,
        },
    )


# ==========================================================
# GENERATE / REFRESH OFFERING PREDICTIONS
# ==========================================================

@login_required
@require_POST
def generate_offering(request, offering_id):
    role = _get_role(request.user)

    offering = get_object_or_404(
        CourseUnitOffering,
        pk=offering_id,
        is_active=True,
    )

    if role == "TEACHER":
        assigned = TeachingAssignment.objects.filter(
            teacher__user=request.user,
            teacher__is_active=True,
            offering=offering,
        ).exists()

        if not assigned:
            raise PermissionDenied

    elif role != "ADMIN":
        raise PermissionDenied

    predictions = generate_offering_risk_predictions(
        offering
    )

    messages.success(
        request,
        (
            f"Generated or refreshed {len(predictions)} "
            "unit risk predictions."
        ),
    )

    if role == "ADMIN":
        return redirect("risk_predictions:admin_dashboard")

    return redirect("risk_predictions:teacher_dashboard")


# ==========================================================
# RECORD ACADEMIC SUPPORT INTERVENTION
# ==========================================================

@login_required
@require_POST
def create_intervention(request, prediction_id):
    role = _get_role(request.user)

    prediction = get_object_or_404(
        RiskPrediction.objects.select_related(
            "unit_enrollment__offering",
            "unit_enrollment__student",
        ),
        pk=prediction_id,
    )

    offering = prediction.unit_enrollment.offering

    if role == "TEACHER":
        assigned = TeachingAssignment.objects.filter(
            teacher__user=request.user,
            teacher__is_active=True,
            offering=offering,
        ).exists()

        if not assigned:
            raise PermissionDenied

    elif role != "ADMIN":
        raise PermissionDenied

    action = request.POST.get("action", "").strip()
    notes = request.POST.get("notes", "").strip()
    follow_up_value = request.POST.get(
        "follow_up_date",
        "",
    ).strip()

    valid_actions = [
        choice[0]
        for choice in RiskIntervention.Action.choices
    ]

    redirect_url = (
        "risk_predictions:admin_dashboard"
        if role == "ADMIN"
        else "risk_predictions:teacher_dashboard"
    )

    if action not in valid_actions:
        messages.error(
            request,
            "Select a valid intervention action.",
        )

        return redirect(redirect_url)

    follow_up_date = None

    if follow_up_value:
        try:
            follow_up_date = date.fromisoformat(
                follow_up_value
            )

        except ValueError:
            messages.error(
                request,
                "Enter a valid follow-up date.",
            )

            return redirect(redirect_url)

    if (
        follow_up_date
        and follow_up_date < timezone.localdate()
    ):
        messages.error(
            request,
            "The follow-up date cannot be in the past.",
        )

        return redirect(redirect_url)

    RiskIntervention.objects.create(
        prediction=prediction,
        action=action,
        notes=notes,
        follow_up_date=follow_up_date,
        created_by=request.user,
    )

    messages.success(
        request,
        "Academic support intervention recorded.",
    )

    return redirect(redirect_url)