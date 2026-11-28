from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from school.models import CourseUnitOffering
from students.models import Student, UnitEnrollment
from teachers.models import TeacherProfile

from .forms import AttendanceMarkFormSet, AttendanceSessionForm
from .models import AttendanceRecord, AttendanceSession
from .services import (
    correct_attendance,
    create_attendance_session,
    get_attendance_summary,
    get_offering_lesson_summary,
    get_session_records,
    get_session_roster,
    submit_attendance,
    teacher_can_manage_offering,
)


def is_admin(user):
    return user.is_authenticated and (
        user.is_superuser or user.role == "ADMIN"
    )


def is_teacher(user):
    return user.is_authenticated and user.role == "TEACHER"


def is_student(user):
    return user.is_authenticated and user.role == "STUDENT"


def require_role(user, role):
    if role == "ADMIN" and is_admin(user):
        return

    if role == "TEACHER" and is_teacher(user):
        return

    if role == "STUDENT" and is_student(user):
        return

    raise PermissionDenied(
        "You do not have permission to access this page."
    )


def get_teacher_profile(user):
    try:
        return user.teacher_profile
    except TeacherProfile.DoesNotExist:
        raise PermissionDenied(
            "Your account has no teacher profile."
        )


def get_student_profile(user):
    try:
        return user.student_profile
    except Student.DoesNotExist:
        raise PermissionDenied(
            "Your account has no student profile."
        )


def _get_next_lesson_number(offering):
    used_numbers = set(
        AttendanceSession.objects.filter(offering=offering)
        .exclude(status=AttendanceSession.Status.CANCELLED)
        .values_list("lesson_number", flat=True)
    )
    for num in range(1, offering.planned_lessons + 1):
        if num not in used_numbers:
            return num
    return None


@login_required
def teacher_units(request):
    """Keep the old attendance URL working."""
    require_role(request.user, "TEACHER")
    return redirect("teachers:units")


@login_required
def teacher_unit_detail(request, offering_id):
    """Redirect the old attendance URL to the integrated unit page."""
    require_role(request.user, "TEACHER")
    return redirect("teachers:unit_detail", pk=offering_id)


@login_required
def attendance_desk(request, offering_id, session_id=None):
    """
    Single-page Attendance Desk for teachers:
    - Create a new lesson inline
    - Switch between unit lessons
    - Search students fast & mark Present / Absent / Late / Excused
    - Save or correct attendance with one button
    """
    require_role(request.user, "TEACHER")
    teacher = get_teacher_profile(request.user)

    offering = get_object_or_404(
        CourseUnitOffering.objects.select_related(
            "course",
            "course_unit",
            "academic_year",
            "semester",
        ),
        pk=offering_id,
    )

    if not teacher_can_manage_offering(teacher, offering):
        raise PermissionDenied(
            "You are not assigned to this course unit."
        )

    sessions = list(
        AttendanceSession.objects.filter(offering=offering)
        .annotate(record_count=Count("attendance_records"))
        .order_by("-lesson_number", "-session_date")
    )

    next_lesson_number = _get_next_lesson_number(offering)
    is_creating_lesson = (
        request.method == "POST"
        and request.POST.get("action") == "create_lesson"
    )

    session_form = AttendanceSessionForm(
        request.POST if is_creating_lesson else None,
        initial={
            "session_date": timezone.localdate(),
            "lesson_number": next_lesson_number or 1,
        },
    )

    if is_creating_lesson:
        if not offering.is_active:
            messages.error(request, "This unit offering is inactive.")
            return redirect("attendance:desk", offering_id=offering.pk)

        if not next_lesson_number:
            messages.warning(
                request,
                f"All {offering.planned_lessons} planned lessons for this unit have already been scheduled.",
            )
            return redirect("attendance:desk", offering_id=offering.pk)

        if session_form.is_valid():
            chosen_lesson_number = (
                session_form.cleaned_data.get("lesson_number")
                or next_lesson_number
            )
            chosen_date = (
                session_form.cleaned_data.get("session_date")
                or timezone.localdate()
            )
            try:
                new_session = create_attendance_session(
                    teacher=teacher,
                    offering_id=offering.pk,
                    session_date=chosen_date,
                    lesson_number=chosen_lesson_number,
                    topic=session_form.cleaned_data.get("topic", ""),
                )
                messages.success(
                    request,
                    f"Lesson {new_session.lesson_number} created. Mark attendance below.",
                )
                return redirect(
                    "attendance:desk_session",
                    offering_id=offering.pk,
                    session_id=new_session.pk,
                )
            except ValidationError as error:
                messages.error(request, " ".join(error.messages))
        else:
            for field_name, field_errors in session_form.errors.items():
                for err in field_errors:
                    label = (
                        session_form.fields[field_name].label
                        if field_name in session_form.fields
                        else field_name
                    )
                    messages.error(request, f"{label}: {err}")

    active_session = None
    if session_id:
        active_session = get_object_or_404(
            AttendanceSession,
            pk=session_id,
            offering=offering,
        )
    else:
        requested_session = request.GET.get("session")
        if requested_session:
            active_session = next(
                (s for s in sessions if str(s.pk) == str(requested_session)),
                None,
            )
        if not active_session and sessions:
            active_session = (
                next(
                    (
                        s
                        for s in sessions
                        if s.status == AttendanceSession.Status.SCHEDULED
                    ),
                    None,
                )
                or sessions[0]
            )

    roster = []
    rows = []
    formset = None
    is_correction = False
    can_mark = False

    if active_session and active_session.status != AttendanceSession.Status.CANCELLED:
        can_mark = active_session.teacher_id == teacher.pk
        is_correction = active_session.status == AttendanceSession.Status.COMPLETED

        if is_correction:
            saved_records = list(get_session_records(active_session))
            roster = [rec.unit_enrollment for rec in saved_records]
            initial = [
                {
                    "enrollment_id": rec.unit_enrollment_id,
                    "status": rec.status,
                    "remarks": rec.remarks,
                }
                for rec in saved_records
            ]
        else:
            roster = list(get_session_roster(active_session))
            initial = [
                {
                    "enrollment_id": enrollment.pk,
                    "status": AttendanceRecord.Status.PRESENT,
                    "remarks": "",
                }
                for enrollment in roster
            ]

        if (
            request.method == "POST"
            and request.POST.get("action") == "save_attendance"
        ):
            if not can_mark:
                raise PermissionDenied("You cannot mark another teacher's session.")
            formset = AttendanceMarkFormSet(request.POST, initial=initial)
            if formset.is_valid():
                attendance_data = [
                    {
                        "enrollment_id": f.cleaned_data["enrollment_id"],
                        "status": f.cleaned_data["status"],
                        "remarks": f.cleaned_data["remarks"],
                    }
                    for f in formset
                ]
                try:
                    if is_correction:
                        correct_attendance(
                            session_id=active_session.pk,
                            teacher=teacher,
                            attendance_data=attendance_data,
                        )
                        messages.success(
                            request,
                            f"Lesson {active_session.lesson_number} attendance updated.",
                        )
                    else:
                        submit_attendance(
                            session_id=active_session.pk,
                            teacher=teacher,
                            attendance_data=attendance_data,
                        )
                        messages.success(
                            request,
                            f"Lesson {active_session.lesson_number} attendance saved.",
                        )
                    return redirect(
                        "attendance:desk_session",
                        offering_id=offering.pk,
                        session_id=active_session.pk,
                    )
                except ValidationError as error:
                    messages.error(request, " ".join(error.messages))
            else:
                for err in formset.non_form_errors():
                    messages.error(request, err)
                for f in formset:
                    for field_name, field_errors in f.errors.items():
                        for err in field_errors:
                            messages.error(request, f"{field_name}: {err}")
        else:
            formset = AttendanceMarkFormSet(initial=initial)

        rows = list(zip(formset.forms, roster))

    lesson_summary = get_offering_lesson_summary(offering)

    return render(
        request,
        "attendance/attendance_desk.html",
        {
            "offering": offering,
            "sessions": sessions,
            "active_session": active_session,
            "session_form": session_form,
            "next_lesson_number": next_lesson_number,
            "rows": rows,
            "roster": roster,
            "formset": formset,
            "is_correction": is_correction,
            "can_mark": can_mark,
            "lesson_summary": lesson_summary,
            "status_choices": AttendanceRecord.Status.choices,
        },
    )


@login_required
def create_session(request, offering_id):
    """Redirect directly into the single-page attendance desk."""
    require_role(request.user, "TEACHER")
    return redirect("attendance:desk", offering_id=offering_id)


@login_required
def mark_attendance(request, session_id):
    """Redirect directly into the single-page attendance desk for this session."""
    require_role(request.user, "TEACHER")
    session = get_object_or_404(AttendanceSession, pk=session_id)
    return redirect(
        "attendance:desk_session",
        offering_id=session.offering_id,
        session_id=session.pk,
    )


@login_required
def session_detail(request, session_id):
    session = get_object_or_404(
        AttendanceSession.objects.select_related(
            "offering",
            "offering__course",
            "offering__course_unit",
            "teacher",
            "teacher__user",
        ),
        pk=session_id,
    )

    if is_teacher(request.user):
        teacher = get_teacher_profile(request.user)
        if session.teacher_id != teacher.pk:
            raise PermissionDenied("You cannot view another teacher's attendance.")
        return redirect(
            "attendance:desk_session",
            offering_id=session.offering_id,
            session_id=session.pk,
        )

    if not is_admin(request.user):
        raise PermissionDenied("You do not have permission to view this session.")

    records = get_session_records(session)

    return render(
        request,
        "attendance/session_detail.html",
        {
            "session": session,
            "records": records,
            "can_edit": False,
            "lesson_summary": get_offering_lesson_summary(session.offering),
        },
    )


@login_required
def student_attendance(request):
    require_role(request.user, "STUDENT")
    student = get_student_profile(request.user)

    enrollments = (
        UnitEnrollment.objects
        .filter(
            student=student,
            status=UnitEnrollment.Status.ACTIVE,
            offering__is_active=True,
        )
        .select_related(
            "offering",
            "offering__course",
            "offering__course_unit",
            "offering__academic_year",
            "offering__semester",
        )
        .order_by("-enrollment_date")
    )

    units = [
        {
            "enrollment": enrollment,
            "summary": get_attendance_summary(enrollment),
        }
        for enrollment in enrollments
    ]

    return render(
        request,
        "attendance/student_attendance.html",
        {"units": units},
    )


@login_required
def student_unit_attendance(request, enrollment_id):
    """Redirect the old detail URL to the integrated student unit page."""
    require_role(request.user, "STUDENT")
    student = get_student_profile(request.user)

    enrollment = get_object_or_404(
        UnitEnrollment,
        pk=enrollment_id,
        student=student,
    )

    return redirect("students:unit_detail", pk=enrollment.pk)


@login_required
def admin_attendance(request):
    require_role(request.user, "ADMIN")

    sessions = (
        AttendanceSession.objects
        .select_related(
            "offering",
            "offering__course",
            "offering__course_unit",
            "offering__academic_year",
            "teacher",
            "teacher__user",
        )
        .annotate(record_count=Count("attendance_records"))
        .order_by("-session_date", "-lesson_number")
    )

    return render(
        request,
        "attendance/admin_attendance.html",
        {"sessions": sessions},
    )
