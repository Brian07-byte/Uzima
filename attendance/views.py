
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render

from students.models import Student, UnitEnrollment
from teachers.models import TeacherProfile, TeachingAssignment

from .forms import AttendanceSessionForm, AttendanceMarkFormSet
from .models import AttendanceSession, AttendanceRecord
from .services import (
    correct_attendance,
    create_attendance_session,
    get_attendance_summary,
    get_offering_lesson_summary,
    get_session_records,
    get_session_roster,
    get_teacher_offerings,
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


@login_required
def teacher_units(request):
    """Keep the old attendance URL working."""
    require_role(request.user, "TEACHER")
    return redirect("teachers:units")


@login_required
def teacher_unit_detail(request, offering_id):
    """Redirect the old attendance URL to the integrated unit page."""
    require_role(request.user, "TEACHER")

    return redirect(
        "teachers:unit_detail",
        pk=offering_id,
    )


@login_required
def create_session(request, offering_id):
    require_role(request.user, "TEACHER")
    teacher = get_teacher_profile(request.user)

    assignment = get_object_or_404(
        TeachingAssignment.objects.select_related(
            "offering",
            "offering__course",
            "offering__course_unit",
        ),
        teacher=teacher,
        offering_id=offering_id,
        offering__is_active=True,
    )

    total_lessons = 10

    completed_count = AttendanceSession.objects.filter(
        offering=assignment.offering,
        status=AttendanceSession.Status.COMPLETED,
    ).count()

    pending_session = (
        AttendanceSession.objects.filter(
            offering=assignment.offering,
            status=AttendanceSession.Status.SCHEDULED,
        )
        .order_by("lesson_number")
        .first()
    )

    if pending_session:
        messages.warning(
            request,
            f"Please complete Lesson {pending_session.lesson_number} "
            "before creating another lesson.",
        )
        return redirect(
            "attendance:mark",
            session_id=pending_session.pk,
        )

    next_lesson_number = completed_count + 1

    if next_lesson_number > total_lessons:
        messages.info(
            request,
            "All 10 attendance lessons for this unit have been completed.",
        )
        return redirect(
            "teachers:unit_detail",
            pk=assignment.offering_id,
        )

    if request.method == "POST":
        form = AttendanceSessionForm(request.POST)
    else:
        form = AttendanceSessionForm(
            initial={"lesson_number": next_lesson_number}
        )

    form.fields["lesson_number"].disabled = True
    form.fields["lesson_number"].initial = next_lesson_number

    if request.method == "POST" and form.is_valid():
        try:
            session = create_attendance_session(
                teacher=teacher,
                offering_id=assignment.offering_id,
                session_date=form.cleaned_data["session_date"],
                lesson_number=next_lesson_number,
                topic=form.cleaned_data["topic"],
            )

            messages.success(
                request,
                f"Lesson {next_lesson_number} created successfully.",
            )

            return redirect(
                "attendance:mark",
                session_id=session.pk,
            )

        except ValidationError as error:
            form.add_error(None, error)

    return render(
        request,
        "attendance/session_form.html",
        {
            "form": form,
            "offering": assignment.offering,
            "next_lesson_number": next_lesson_number,
            "total_lessons": total_lessons,
            "completed_count": completed_count,
            "remaining_lessons": total_lessons - completed_count,
        },
    )


@login_required
def mark_attendance(request, session_id):
    require_role(request.user, "TEACHER")
    teacher = get_teacher_profile(request.user)

    session = get_object_or_404(
        AttendanceSession.objects.select_related(
            "offering",
            "offering__course_unit",
            "offering__course",
            "teacher",
        ),
        pk=session_id,
        teacher=teacher,
    )

    if not teacher_can_manage_offering(teacher, session.offering):
        raise PermissionDenied(
            "You are not assigned to this course unit."
        )

    lesson_summary = get_offering_lesson_summary(session.offering)

    if session.status == AttendanceSession.Status.CANCELLED:
        messages.error(
            request,
            "Attendance for a cancelled lesson cannot be changed.",
        )
        return redirect(
            "teachers:unit_detail",
            pk=session.offering_id,
        )

    is_correction = (
        session.status == AttendanceSession.Status.COMPLETED
    )

    if is_correction:
        saved_records = list(get_session_records(session))

        if not saved_records:
            messages.error(
                request,
                "This completed lesson has no attendance records.",
            )
            return redirect(
                "teachers:unit_detail",
                pk=session.offering_id,
            )

        # Preserve the original roster when correcting a completed lesson.
        roster = [
            record.unit_enrollment
            for record in saved_records
        ]

        initial = [
            {
                "enrollment_id": record.unit_enrollment_id,
                "status": record.status,
                "remarks": record.remarks,
            }
            for record in saved_records
        ]

    else:
        roster = list(get_session_roster(session))

        initial = [
            {
                "enrollment_id": enrollment.pk,
                "status": AttendanceRecord.Status.PRESENT,
                "remarks": "",
            }
            for enrollment in roster
        ]

        if not roster:
            messages.warning(
                request,
                "There are no active students enrolled in this unit.",
            )
            return redirect(
                "teachers:unit_detail",
                pk=session.offering_id,
            )

    if request.method == "POST":
        formset = AttendanceMarkFormSet(request.POST)
    else:
        formset = AttendanceMarkFormSet(initial=initial)

    if request.method == "POST" and formset.is_valid():
        attendance_data = [
            {
                "enrollment_id": form.cleaned_data["enrollment_id"],
                "status": form.cleaned_data["status"],
                "remarks": form.cleaned_data["remarks"],
            }
            for form in formset
        ]

        try:
            if is_correction:
                correct_attendance(
                    session_id=session.pk,
                    teacher=teacher,
                    attendance_data=attendance_data,
                )

                messages.success(
                    request,
                    "Attendance corrections saved successfully.",
                )

            else:
                submit_attendance(
                    session_id=session.pk,
                    teacher=teacher,
                    attendance_data=attendance_data,
                )

                messages.success(
                    request,
                    "Attendance saved successfully.",
                )

            return redirect(
                "attendance:session_detail",
                session_id=session.pk,
            )

        except ValidationError as error:
            messages.error(
                request,
                " ".join(error.messages),
            )

    # Pair every form with its corresponding student.
    # The template must iterate over rows, not independently over formset
    # and roster.
    rows = list(zip(formset.forms, roster))

    return render(
        request,
        "attendance/mark_attendance.html",
        {
            "session": session,
            "roster": roster,
            "rows": rows,
            "formset": formset,
            "is_correction": is_correction,
            "lesson_summary": lesson_summary,
        },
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

    can_edit = False

    if is_teacher(request.user):
        teacher = get_teacher_profile(request.user)

        if session.teacher_id != teacher.pk:
            raise PermissionDenied(
                "You cannot view another teacher's attendance."
            )

        can_edit = (
            session.status == AttendanceSession.Status.COMPLETED
            and teacher_can_manage_offering(
                teacher,
                session.offering,
            )
        )

    elif not is_admin(request.user):
        raise PermissionDenied(
            "You do not have permission to view this session."
        )

    records = get_session_records(session)

    return render(
        request,
        "attendance/session_detail.html",
        {
            "session": session,
            "records": records,
            "can_edit": can_edit,
            "lesson_summary": get_offering_lesson_summary(
                session.offering
            ),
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

    return redirect(
        "students:unit_detail",
        pk=enrollment.pk,
    )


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
        .annotate(
            record_count=Count("attendance_records")
        )
        .order_by(
            "-session_date",
            "-lesson_number",
        )
    )

    return render(
        request,
        "attendance/admin_attendance.html",
        {"sessions": sessions},
    )
