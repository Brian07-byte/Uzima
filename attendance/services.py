from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from school.models import CourseUnitOffering
from students.models import UnitEnrollment
from teachers.models import TeachingAssignment

from .models import AttendanceSession, AttendanceRecord


def get_active_enrollments(offering):
    """Return the active student enrollments for one unit offering."""
    return (
        UnitEnrollment.objects
        .filter(
            offering=offering,
            status=UnitEnrollment.Status.ACTIVE,
        )
        .select_related("student", "student__user", "offering")
        .order_by("student__admission_number")
    )


def teacher_can_manage_offering(teacher, offering):
    """Check that an active teacher is assigned to this exact offering."""
    if not teacher or not offering or not teacher.is_active:
        return False

    return TeachingAssignment.objects.filter(
        teacher=teacher,
        offering=offering,
    ).exists()


def get_teacher_offerings(teacher):
    """Return active offerings assigned to a teacher."""
    if not teacher or not teacher.is_active:
        return CourseUnitOffering.objects.none()

    return (
        CourseUnitOffering.objects
        .filter(
            teaching_assignments__teacher=teacher,
            is_active=True,
        )
        .select_related("course", "course_unit", "academic_year", "semester")
        .distinct()
        .order_by(
            "academic_year__name",
            "semester__semester_number",
            "course_unit__name",
        )
    )


@transaction.atomic
def create_attendance_session(
    *,
    teacher,
    offering_id,
    session_date,
    lesson_number,
    topic="",
):
    """Create a scheduled attendance session for an assigned unit."""
    try:
        offering = (
            CourseUnitOffering.objects
            .select_for_update()
            .get(pk=offering_id, is_active=True)
        )
    except CourseUnitOffering.DoesNotExist:
        raise ValidationError(
            "The selected course unit does not exist or is inactive."
        )

    if not teacher or not teacher.is_active:
        raise PermissionDenied("Your teacher profile is inactive or unavailable.")

    if not teacher_can_manage_offering(teacher, offering):
        raise PermissionDenied("You are not assigned to this course unit.")

    if not get_active_enrollments(offering).exists():
        raise ValidationError(
            "There are no active students enrolled in this unit."
        )

    session = AttendanceSession(
        offering=offering,
        teacher=teacher,
        session_date=session_date,
        lesson_number=lesson_number,
        topic=topic,
        status=AttendanceSession.Status.SCHEDULED,
    )
    session.full_clean()
    session.save()
    return session


def get_session_roster(session):
    """Return the current active roster for a session that is not yet marked."""
    if not session:
        return UnitEnrollment.objects.none()

    return get_active_enrollments(session.offering)


def get_session_records(session):
    """Return the saved attendance rows, including students later withdrawn."""
    if not session:
        return AttendanceRecord.objects.none()

    return (
        session.attendance_records
        .select_related("unit_enrollment__student__user")
        .order_by("unit_enrollment__student__admission_number")
    )


def _validate_teacher_session_access(session, teacher):
    if not teacher or not teacher.is_active:
        raise PermissionDenied("Your teacher profile is inactive or unavailable.")

    if session.teacher_id != teacher.pk:
        raise PermissionDenied("You cannot change another teacher's attendance.")

    if not teacher_can_manage_offering(teacher, session.offering):
        raise PermissionDenied("You are no longer assigned to this course unit.")

    if session.status == AttendanceSession.Status.CANCELLED:
        raise ValidationError("Attendance cannot be changed for a cancelled session.")

    if session.session_date > timezone.localdate():
        raise ValidationError("Attendance cannot be submitted before the lesson date.")


def _validate_attendance_data(attendance_data, roster):
    if not isinstance(attendance_data, (list, tuple)):
        raise ValidationError("Invalid attendance submission.")

    expected_ids = {enrollment.pk for enrollment in roster}
    submitted_ids = []

    for item in attendance_data:
        if not isinstance(item, dict):
            raise ValidationError("Invalid attendance record submitted.")

        if "enrollment_id" not in item or "status" not in item:
            raise ValidationError("An attendance record is missing required information.")

        enrollment_id = item["enrollment_id"]
        if isinstance(enrollment_id, bool) or not isinstance(enrollment_id, int):
            raise ValidationError("Invalid student enrollment identifier.")

        submitted_ids.append(enrollment_id)

    if len(submitted_ids) != len(set(submitted_ids)):
        raise ValidationError("A student cannot appear more than once.")

    if set(submitted_ids) != expected_ids:
        raise ValidationError(
            "The submitted students do not match this lesson's roster. "
            "Refresh the page and try again."
        )

    allowed_statuses = {value for value, label in AttendanceRecord.Status.choices}
    prepared = []

    for item in attendance_data:
        status = item["status"]
        remarks = item.get("remarks", "")

        if status not in allowed_statuses:
            raise ValidationError("An invalid attendance status was submitted.")

        if not isinstance(remarks, str):
            raise ValidationError("Attendance remarks must be text.")

        if len(remarks) > 255:
            raise ValidationError("Remarks cannot exceed 255 characters.")

        prepared.append({
            "enrollment_id": item["enrollment_id"],
            "status": status,
            "remarks": remarks.strip(),
        })

    return prepared


@transaction.atomic
def submit_attendance(*, session_id, teacher, attendance_data):
    """Save attendance for the first time and complete the session."""
    try:
        session = (
            AttendanceSession.objects
            .select_for_update()
            .select_related("offering", "teacher")
            .get(pk=session_id)
        )
    except AttendanceSession.DoesNotExist:
        raise ValidationError("The attendance session does not exist.")

    _validate_teacher_session_access(session, teacher)

    if session.status != AttendanceSession.Status.SCHEDULED:
        raise ValidationError("This attendance session has already been submitted.")

    roster = list(get_session_roster(session))
    if not roster:
        raise ValidationError("There are no active students enrolled in this unit.")

    if session.attendance_records.exists():
        raise ValidationError(
            "Attendance records already exist for this session. "
            "Please review the session instead of submitting it again."
        )

    prepared = _validate_attendance_data(attendance_data, roster)
    enrollment_map = {enrollment.pk: enrollment for enrollment in roster}

    records = [
        AttendanceRecord(
            session=session,
            unit_enrollment=enrollment_map[item["enrollment_id"]],
            status=item["status"],
            remarks=item["remarks"],
        )
        for item in prepared
    ]

    for record in records:
        record.full_clean()

    AttendanceRecord.objects.bulk_create(records)

    session.status = AttendanceSession.Status.COMPLETED
    session.full_clean()
    session.save(update_fields=["status", "updated_at"])

    return session


@transaction.atomic
def correct_attendance(*, session_id, teacher, attendance_data):
    """Allow the assigned teacher to correct records on a completed session."""
    try:
        session = (
            AttendanceSession.objects
            .select_for_update()
            .select_related("offering", "teacher")
            .get(pk=session_id)
        )
    except AttendanceSession.DoesNotExist:
        raise ValidationError("The attendance session does not exist.")

    _validate_teacher_session_access(session, teacher)

    if session.status != AttendanceSession.Status.COMPLETED:
        raise ValidationError("Only completed attendance can be corrected.")

    records = list(get_session_records(session))
    if not records:
        raise ValidationError("This session has no saved attendance records to correct.")

    # Use the original saved roster so later withdrawals do not remove students
    # from an already completed lesson.
    roster = [record.unit_enrollment for record in records]
    prepared = _validate_attendance_data(attendance_data, roster)
    records_by_enrollment = {
        record.unit_enrollment_id: record for record in records
    }

    for item in prepared:
        record = records_by_enrollment[item["enrollment_id"]]
        record.status = item["status"]
        record.remarks = item["remarks"]
        record.full_clean()
        record.save(update_fields=["status", "remarks", "updated_at"])

    return session


def get_attendance_summary(unit_enrollment):
    """Calculate attendance for one student's enrollment in one unit."""
    records = AttendanceRecord.objects.filter(
        unit_enrollment=unit_enrollment,
        session__offering=unit_enrollment.offering,
        session__status=AttendanceSession.Status.COMPLETED,
    )

    totals = records.aggregate(
        total_records=Count("id"),
        present=Count("id", filter=Q(status=AttendanceRecord.Status.PRESENT)),
        late=Count("id", filter=Q(status=AttendanceRecord.Status.LATE)),
        absent=Count("id", filter=Q(status=AttendanceRecord.Status.ABSENT)),
        excused=Count("id", filter=Q(status=AttendanceRecord.Status.EXCUSED)),
    )

    eligible_sessions = totals["present"] + totals["late"] + totals["absent"]
    attended_sessions = totals["present"] + totals["late"]

    percentage = (
        round((attended_sessions / eligible_sessions) * 100, 2)
        if eligible_sessions
        else None
    )

    return {
        **totals,
        "eligible_sessions": eligible_sessions,
        "attended_sessions": attended_sessions,
        "percentage": percentage,
    }


def get_unit_attendance_overview(offering):
    """Return active students and their attendance summaries for one offering."""
    return [
        {
            "enrollment": enrollment,
            "summary": get_attendance_summary(enrollment),
        }
        for enrollment in get_active_enrollments(offering)
    ]
