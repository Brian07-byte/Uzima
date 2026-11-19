
from datetime import date, datetime
from decimal import Decimal

from django.utils import timezone

from academics.models import Assessment, AssessmentSubmission
from attendance.models import AttendanceRecord, AttendanceSession
from students.models import UnitEnrollment


COURSEWORK_TYPES = (
    Assessment.Type.CAT_1,
    Assessment.Type.CAT_2,
    Assessment.Type.ASSIGNMENT_1,
    Assessment.Type.ASSIGNMENT_2,
)

COURSEWORK_MAXIMUM = Decimal("30")


ATTENDED_STATUSES = (
    AttendanceRecord.Status.PRESENT,
    AttendanceRecord.Status.LATE,
)


def _percentage(numerator, denominator):
    """Return a percentage safely, including when the denominator is zero."""
    if not denominator:
        return 0.0

    return round((float(numerator) / float(denominator)) * 100, 2)


def _normalise_datetime(value):
    """Ensure a datetime is timezone-aware."""
    if timezone.is_naive(value):
        return timezone.make_aware(
            value,
            timezone.get_current_timezone(),
        )

    return value


def _is_due(due_date, as_of):
    """Check whether a date or datetime deadline has passed."""
    if due_date is None:
        return False

    if isinstance(due_date, datetime):
        due_datetime = _normalise_datetime(due_date)
        return due_datetime <= as_of

    if isinstance(due_date, date):
        return due_date <= as_of.date()

    return False


def _date_to_string(value):
    """Convert dates and datetimes into JSON-friendly strings."""
    if value is None:
        return None

    return value.isoformat()


def _get_attendance_features(enrollment, as_of, point_in_time):
    """
    Extract attendance features for one unit enrollment.

    PRESENT and LATE count as attended.
    ABSENT counts as not attended.
    EXCUSED is excluded from the attendance denominator.
    Missing records remain unverified and are not counted as attended.
    """

    offering = enrollment.offering

    sessions = list(
        AttendanceSession.objects.filter(
            offering=offering,
            status=AttendanceSession.Status.COMPLETED,
            session_date__lte=as_of.date(),
        ).order_by(
            "session_date",
            "lesson_number",
            "pk",
        )
    )

    # A historical snapshot must not use sessions whose current state
    # was modified after the requested prediction time.
    if point_in_time:
        sessions = [
            session
            for session in sessions
            if session.updated_at <= as_of
        ]

    session_ids = [session.pk for session in sessions]

    records = AttendanceRecord.objects.filter(
        session_id__in=session_ids,
        unit_enrollment=enrollment,
        recorded_at__lte=as_of,
        updated_at__lte=as_of,
    )

    records_by_session = {
        record.session_id: record
        for record in records
    }

    status_counts = {
        status: 0
        for status, label in AttendanceRecord.Status.choices
    }

    history = []

    for session in sessions:
        record = records_by_session.get(session.pk)

        if record is None:
            history.append(None)
            continue

        status_counts[record.status] += 1
        history.append(record.status)

    completed_lessons = len(sessions)

    present_count = status_counts[AttendanceRecord.Status.PRESENT]
    late_count = status_counts[AttendanceRecord.Status.LATE]
    absent_count = status_counts[AttendanceRecord.Status.ABSENT]
    excused_count = status_counts[AttendanceRecord.Status.EXCUSED]

    attended_lessons = present_count + late_count

    recorded_lessons = sum(status_counts.values())

    # Excused lessons are removed from the eligible attendance denominator.
    # Missing records remain in the denominator because attendance
    # has not been verified for those lessons.
    eligible_lessons = completed_lessons - excused_count

    recorded_eligible_lessons = attended_lessons + absent_count

    attendance_percentage = _percentage(
        attended_lessons,
        eligible_lessons,
    )

    recorded_attendance_percentage = _percentage(
        attended_lessons,
        recorded_eligible_lessons,
    )

    attendance_coverage_percentage = _percentage(
        recorded_lessons,
        completed_lessons,
    )

    def calculate_window_rate(window):
        """
        Calculate attendance for a group of recent lessons.

        Excused lessons are excluded.
        Missing records remain in the denominator.
        """

        eligible_statuses = [
            status
            for status in window
            if status != AttendanceRecord.Status.EXCUSED
        ]

        attended = sum(
            status in ATTENDED_STATUSES
            for status in eligible_statuses
            if status is not None
        )

        return _percentage(
            attended,
            len(eligible_statuses),
        )

    recent_history = history[-5:]
    previous_history = history[-10:-5]

    recent_attendance_percentage = calculate_window_rate(
        recent_history
    )

    previous_attendance_percentage = calculate_window_rate(
        previous_history
    )

    attendance_trend = round(
        recent_attendance_percentage - previous_attendance_percentage,
        2,
    )

    consecutive_absences = 0

    for status in reversed(history):
        if status == AttendanceRecord.Status.ABSENT:
            consecutive_absences += 1
        else:
            break

    return {
        "completed_lessons": completed_lessons,
        "recorded_lessons": recorded_lessons,
        "missing_attendance_records": completed_lessons - recorded_lessons,
        "present_count": present_count,
        "late_count": late_count,
        "absent_count": absent_count,
        "excused_count": excused_count,
        "attended_lessons": attended_lessons,
        "eligible_lessons": eligible_lessons,
        "attendance_percentage": attendance_percentage,
        "recorded_attendance_percentage": recorded_attendance_percentage,
        "attendance_coverage_percentage": attendance_coverage_percentage,
        "recent_attendance_percentage": recent_attendance_percentage,
        "previous_attendance_percentage": previous_attendance_percentage,
        "attendance_trend": attendance_trend,
        "consecutive_absences": consecutive_absences,
    }


def _get_submission_as_of(submission, as_of):
    """Return a submission only if it existed by the prediction time."""
    if submission is None:
        return None

    if submission.submitted_at is None:
        return None

    if submission.submitted_at > as_of:
        return None

    return submission


def _was_published_by(assessment, submission, as_of, point_in_time):
    """
    Determine whether an assessment was published by the prediction time.

    If the Assessment model has a published_at field, use it.

    For older records without publication timestamps, a submission made
    by the prediction time is evidence that the assessment was available.

    Historical publication cannot otherwise be established reliably.
    """

    if not point_in_time:
        return assessment.is_published

    published_at = getattr(assessment, "published_at", None)

    if published_at is not None:
        published_at = _normalise_datetime(published_at)
        return published_at <= as_of

    # A submission is evidence that the assessment was available.
    if submission is not None:
        return True

    return False


def _get_assessment_status(
    assessment,
    submission,
    as_of,
    point_in_time,
):
    """
    Determine the assessment status at a particular point in time.

    Returns:
        status
        submission
        marks
        published
    """

    submission = _get_submission_as_of(
        submission,
        as_of,
    )

    published = _was_published_by(
        assessment,
        submission,
        as_of,
        point_in_time,
    )

    if not published:
        if point_in_time and assessment.is_published:
            status = "PUBLICATION_TIME_UNKNOWN"
        else:
            status = "NOT_PUBLISHED"

        return status, submission, None, False

    if submission is not None:
        marks = submission.marks

        if marks is not None:
            marked_at = submission.marked_at

            if marked_at is not None and marked_at <= as_of:
                return "MARKED", submission, marks, True

            # Legacy records may have marks but no marking timestamp.
            # Accept them for live extraction, but never for historical
            # point-in-time extraction.
            if marked_at is None and not point_in_time:
                return "MARKED", submission, marks, True

        return "SUBMITTED_AWAITING_MARK", submission, None, True

    if assessment.due_date is None:
        return "NO_DEADLINE", None, None, True

    if _is_due(assessment.due_date, as_of):
        return "MISSED", None, None, True

    return "NOT_DUE", None, None, True


def _get_coursework_features(enrollment, as_of, point_in_time):
    """
    Extract CAT and assignment features.

    The final examination is deliberately excluded from this function.
    """

    assessments = Assessment.objects.filter(
        offering=enrollment.offering,
        assessment_type__in=COURSEWORK_TYPES,
        created_at__lte=as_of,
    ).order_by("created_at", "pk")

    submissions = AssessmentSubmission.objects.filter(
        assessment__in=assessments,
        unit_enrollment=enrollment,
    ).select_related("assessment")

    submissions_by_assessment = {
        submission.assessment_id: submission
        for submission in submissions
    }

    assessments_by_type = {
        assessment.assessment_type: assessment
        for assessment in assessments
    }

    components = {}

    status_counts = {
        "MARKED": 0,
        "SUBMITTED_AWAITING_MARK": 0,
        "MISSED": 0,
        "NOT_DUE": 0,
        "NOT_PUBLISHED": 0,
        "PUBLICATION_TIME_UNKNOWN": 0,
        "NO_DEADLINE": 0,
        "NOT_CREATED": 0,
    }

    earned_marks = Decimal("0")
    marked_maximum = Decimal("0")
    published_maximum = Decimal("0")

    submitted_count = 0
    marked_count = 0
    missed_count = 0
    published_count = 0

    for assessment_type in COURSEWORK_TYPES:
        assessment = assessments_by_type.get(assessment_type)

        if assessment is None:
            status_counts["NOT_CREATED"] += 1

            components[assessment_type] = {
                "status": "NOT_CREATED",
                "marks": None,
                "maximum": float(
                    Assessment.MAX_MARKS[assessment_type]
                ),
                "published": False,
                "submitted": False,
                "due_date": None,
            }

            continue

        submission = submissions_by_assessment.get(assessment.pk)

        status, valid_submission, marks, published = (
            _get_assessment_status(
                assessment,
                submission,
                as_of,
                point_in_time,
            )
        )

        maximum = Decimal(
            str(assessment.max_marks)
        )

        status_counts[status] += 1

        if published:
            published_count += 1
            published_maximum += maximum

        if valid_submission is not None:
            submitted_count += 1

        if status == "MISSED":
            missed_count += 1

        if status == "MARKED" and marks is not None:
            marked_count += 1
            earned_marks += Decimal(str(marks))
            marked_maximum += maximum

        components[assessment_type] = {
            "status": status,
            "marks": float(marks) if marks is not None else None,
            "maximum": float(maximum),
            "published": published,
            "submitted": valid_submission is not None,
            "due_date": _date_to_string(assessment.due_date),
        }

    coursework_percentage_of_total = _percentage(
        earned_marks,
        COURSEWORK_MAXIMUM,
    )

    marked_coursework_percentage = _percentage(
        earned_marks,
        marked_maximum,
    )

    coursework_completion_percentage = _percentage(
        marked_count,
        len(COURSEWORK_TYPES),
    )

    return {
        "components": components,
        "status_counts": status_counts,
        "coursework_earned_marks": float(earned_marks),
        "coursework_maximum": float(COURSEWORK_MAXIMUM),
        "coursework_percentage_of_total": coursework_percentage_of_total,
        "marked_coursework_percentage": marked_coursework_percentage,
        "coursework_completion_percentage": coursework_completion_percentage,
        "coursework_marked_count": marked_count,
        "coursework_submitted_count": submitted_count,
        "coursework_missed_count": missed_count,
        "coursework_published_count": published_count,
        "coursework_published_maximum": float(published_maximum),
        "missing_assessment_count": missed_count,
    }


def extract_unit_features(unit_enrollment, as_of=None):
    """
    Extract ML features for one student enrolled in one course unit.

    Args:
        unit_enrollment:
            A UnitEnrollment instance.

        as_of:
            Optional timezone-aware or naive datetime.
            When supplied, historical point-in-time extraction is used.

    Returns:
        A JSON-friendly dictionary containing identity metadata,
        attendance features and coursework features.

    Important:
        Examination marks and final grades are never included as
        prediction features.
    """

    if not isinstance(unit_enrollment, UnitEnrollment):
        raise TypeError(
            "unit_enrollment must be a UnitEnrollment instance."
        )

    point_in_time = as_of is not None

    if as_of is None:
        as_of = timezone.now()
    else:
        as_of = _normalise_datetime(as_of)

    enrollment = (
        UnitEnrollment.objects
        .select_related(
            "student",
            "offering",
            "offering__course",
            "offering__course_unit",
            "offering__academic_year",
            "offering__semester",
        )
        .get(pk=unit_enrollment.pk)
    )

    attendance_features = _get_attendance_features(
        enrollment,
        as_of,
        point_in_time,
    )

    coursework_features = _get_coursework_features(
        enrollment,
        as_of,
        point_in_time,
    )

    offering = enrollment.offering

    return {
        "unit_enrollment_id": enrollment.pk,
        "student_id": enrollment.student_id,
        "offering_id": offering.pk,
        "course_code": offering.course.code,
        "unit_code": offering.course_unit.code,
        "academic_year": offering.academic_year.name,
        "semester_number": offering.semester.semester_number,
        "study_year": offering.study_year,
        "snapshot_at": as_of.isoformat(),
        "attendance": attendance_features,
        "coursework": coursework_features,
    }
