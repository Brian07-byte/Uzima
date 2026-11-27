from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from academics.models import Assessment  # noqa: F401
from risk_predictions.models import RiskIntervention, RiskPrediction
from risk_predictions.services import (
    evaluate_pre_exam_risk,
    get_admin_risk_summary_data,
    get_student_risk_dashboard_data,
    get_teacher_risk_dashboard_data,
    refresh_offering_risk_predictions,
)
from school.models import CourseUnitOffering
from students.models import Student, UnitEnrollment
from teachers.models import TeacherProfile


def _get_teacher_profile(user):
    profile = getattr(user, "teacher_profile", None)
    if profile is None:
        profile = TeacherProfile.objects.filter(user=user).first()
    if profile is None:
        raise PermissionDenied("Teacher profile required.")
    return profile


def _get_student_profile(user):
    profile = getattr(user, "student_profile", None)
    if profile is None:
        profile = Student.objects.filter(user=user).first()
    if profile is None:
        raise PermissionDenied("Student profile required.")
    return profile


def _require_admin(user):
    if not (user.is_staff or user.is_superuser):
        raise PermissionDenied("Administrator access required.")


@login_required
def risk_home(request):
    user = request.user
    if user.is_staff or user.is_superuser:
        return redirect("risk_predictions:admin_dashboard")
    if hasattr(user, "teacher_profile") or TeacherProfile.objects.filter(user=user).exists():
        return redirect("risk_predictions:teacher_dashboard")
    if hasattr(user, "student_profile") or Student.objects.filter(user=user).exists():
        return redirect("risk_predictions:student_dashboard")
    raise PermissionDenied("No academic role assigned for risk predictions.")


@login_required
def teacher_dashboard(request):
    teacher = _get_teacher_profile(request.user)
    offering_id = request.GET.get("offering") or None
    data = get_teacher_risk_dashboard_data(teacher, offering_id=offering_id)

    context = {
        "teacher": teacher,
        "selected_offering_id": offering_id,
        "action_choices": RiskIntervention.Action.choices,
        **data,
    }
    return render(request, "risk_predictions/teacher_dashboard.html", context)


@login_required
def student_dashboard(request):
    student = _get_student_profile(request.user)
    data = get_student_risk_dashboard_data(student)
    context = {
        "student": student,
        **data,
    }
    return render(request, "risk_predictions/student_dashboard.html", context)


@login_required
def admin_dashboard(request):
    _require_admin(request.user)
    data = get_admin_risk_summary_data()
    return render(request, "risk_predictions/admin_dashboard.html", data)


@login_required
@require_POST
def refresh_offering_risk(request, offering_id):
    teacher = _get_teacher_profile(request.user)
    offering = get_object_or_404(
        CourseUnitOffering.objects.filter(
            pk=offering_id,
            teaching_assignments__teacher=teacher,
        )
    )
    preds = refresh_offering_risk_predictions(offering)
    messages.success(
        request,
        f"Refreshed pre-exam risk predictions for {len(preds)} active enrollment(s) in {offering.course_unit.code}.",
    )
    return redirect("risk_predictions:teacher_dashboard")


@login_required
@require_POST
def log_intervention(request, enrollment_id):
    teacher = _get_teacher_profile(request.user)
    enrollment = get_object_or_404(
        UnitEnrollment.objects.filter(
            pk=enrollment_id,
            offering__teaching_assignments__teacher=teacher,
        )
    )

    prediction = (
        RiskPrediction.objects.filter(unit_enrollment=enrollment)
        .order_by("-generated_at", "-pk")
        .first()
        or evaluate_pre_exam_risk(enrollment, save_snapshot=True)
    )

    action = request.POST.get("action") or RiskIntervention.Action.CONTACTED
    valid_actions = {choice[0] for choice in RiskIntervention.Action.choices}
    if action not in valid_actions:
        action = RiskIntervention.Action.OTHER

    notes = (request.POST.get("notes") or "").strip()
    follow_up_raw = (request.POST.get("follow_up_date") or "").strip()
    follow_up_date = parse_date(follow_up_raw) if follow_up_raw else None

    RiskIntervention.objects.create(
        prediction=prediction,
        action=action,
        notes=notes,
        follow_up_date=follow_up_date,
        status=RiskIntervention.Status.OPEN,
        created_by=request.user,
    )
    student_label = (
        enrollment.student.user.get_full_name()
        or enrollment.student.admission_number
    )
    messages.success(
        request,
        f"Logged {dict(RiskIntervention.Action.choices).get(action, action)} for {student_label}.",
    )
    return redirect("risk_predictions:teacher_dashboard")
