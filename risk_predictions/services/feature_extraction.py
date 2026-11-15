from decimal import Decimal

from django.utils import timezone

from academics.models import Assessment, AssessmentSubmission
from attendance.models import AttendanceRecord, AttendanceSession


CA_ASSESSMENT_TYPES = (
    Assessment.Type.CAT_1,
    Assessment.Type.CAT_2,
    Assessment.Type.ASSIGNMENT_1,
    Assessment.Type.ASSIGNMENT_2,
)

EXAM_ASSESSMENT_TYPE = Assessment.Type.EXAM


def _percentage(numerator, denominator):
    """Calculate a percentage safely."""
    if not denominator:
        return None

    return round((float(numerator) / float(denominator)) * 100, 2)


def _attendance_summary(unit_enrollment):
    """
    Extract attendance from completed sessions for one unit.

    PRESENT and LATE count as attended.
    ABSENT counts as missed.
    EXCUSED is excluded from the percentage.
    """

    completed_sessions = AttendanceSession.objects.filter(
        offering=unit_enrollment.offering,
        status=AttendanceSession.Status.COMPLETED,
    )

    records = list(
        AttendanceRecord.objects.filter(
            unit_enrollment=unit_enrollment,
            session__in=completed_sessions,
        )
        .select_related("session")
        .order_by(
            "session__session_date",
            "session__lesson_number",
            "pk",
        )
    )

    present = 0
    late = 0
    absent = 0
    excused = 0

    for record in records:
        if record.status == AttendanceRecord.Status.PRESENT:
            present += 1
        elif record.status == AttendanceRecord.Status.LATE:
            late += 1
        elif record.status == AttendanceRecord.Status.ABSENT:
            absent += 1
        elif record.status == AttendanceRecord.Status.EXCUSED:
            excused += 1

    attended = present + late
    eligible_count = attended + absent

    eligible_history = [
        record
        for record in records
        if record.status != AttendanceRecord.Status.EXCUSED
    ]

    recent_records = eligible_history[-5:]
    previous_records = eligible_history[-10:-5]

    recent_attended = sum(
        record.status in (
            AttendanceRecord.Status.PRESENT,
            AttendanceRecord.Status.LATE,
        )
        for record in recent_records
    )

    previous_attended = sum(
        record.status in (
            AttendanceRecord.Status.PRESENT,
            AttendanceRecord.Status.LATE,
        )
        for record in previous_records
    )

    recent_rate = _percentage(
        recent_attended,
        len(recent_records),
    )

    previous_rate = _percentage(
        previous_attended,
        len(previous_records),
    )

    if recent_rate is None or previous_rate is None:
        attendance_trend = "INSUFFICIENT_DATA"
    elif recent_rate > previous_rate:
        attendance_trend = "IMPROVING"
    elif recent_rate < previous_rate:
        attendance_trend = "DECLINING"
    else:
        attendance_trend = "STABLE"

    consecutive_absences = 0

    for record in reversed(eligible_history):
        if record.status == AttendanceRecord.Status.ABSENT:
            consecutive_absences += 1
        else:
            break

    return {
        "completed_sessions": completed_sessions.count(),
        "recorded_attendance_sessions": len(records),
        "present_count": present,
        "late_count": late,
        "absent_count": absent,
        "excused_count": excused,
        "attended_count": attended,
        "eligible_attendance_count": eligible_count,
        "attendance_percentage": _percentage(
            attended,
            eligible_count,
        ),
        "absence_percentage": _percentage(
            absent,
            eligible_count,
        ),
        "recent_attendance_percentage": recent_rate,
        "previous_attendance_percentage": previous_rate,
        "attendance_trend": attendance_trend,
        "consecutive_absences": consecutive_absences,
    }


def _assessment_status(assessment, submission, current_time):
    """
    Determine an assessment's status without inventing a zero mark.

    A missed assessment is only identified when it is published,
    its due date has passed and the student has not submitted it.
    """

    if not assessment.is_published:
        return "NOT_PUBLISHED"

    if submission and submission.marks is not None:
        return "MARKED"

    if submission and submission.submitted_at is not None:
        return "AWAITING_MARK"

    if (
        assessment.due_date
        and assessment.due_date <= current_time
    ):
        return "MISSED"

    return "NOT_SUBMITTED"


def _assessment_summary(unit_enrollment):
    """
    Extract CA and examination performance for one unit.

    CA contributes 30 marks:
        CAT 1          5
        CAT 2          5
        Assignment 1  10
        Assignment 2  10

    Examination contributes 70 marks.

    Unmarked work is never silently counted as zero.
    """

    assessments = list(
        Assessment.objects.filter(
            offering=unit_enrollment.offering,
        ).order_by("assessment_type")
    )

    assessment_by_type = {
        assessment.assessment_type: assessment
        for assessment in assessments
    }

    submissions = AssessmentSubmission.objects.filter(
        assessment__offering=unit_enrollment.offering,
        unit_enrollment=unit_enrollment,
    ).select_related("assessment")

    submission_by_assessment = {
        submission.assessment_id: submission
        for submission in submissions
    }

    current_time = timezone.now()

    results = []

    ca_marks_earned = Decimal("0.00")
    ca_marked_maximum = Decimal("0.00")
    ca_marked_count = 0

    exam_marks = None
    exam_status = "NOT_CREATED"

    submitted_count = 0
    awaiting_mark_count = 0
    missed_count = 0
    not_submitted_count = 0
    not_published_count = 0

    all_components_marked = True

    for assessment_type, maximum in Assessment.MAX_MARKS.items():
        assessment = assessment_by_type.get(assessment_type)

        if assessment is None:
            status = "NOT_CREATED"
            marks_awarded = None
            percentage = None
            all_components_marked = False

        else:
            submission = submission_by_assessment.get(
                assessment.pk
            )

            status = _assessment_status(
                assessment,
                submission,
                current_time,
            )

            marks_awarded = (
                float(submission.marks)
                if submission and submission.marks is not None
                else None
            )

            percentage = (
                round(
                    (marks_awarded / float(maximum)) * 100,
                    2,
                )
                if marks_awarded is not None
                else None
            )

            if submission and submission.submitted_at is not None:
                submitted_count += 1

            if status == "AWAITING_MARK":
                awaiting_mark_count += 1
                all_components_marked = False

            elif status == "MISSED":
                missed_count += 1
                all_components_marked = False

            elif status == "NOT_SUBMITTED":
                not_submitted_count += 1
                all_components_marked = False

            elif status == "NOT_PUBLISHED":
                not_published_count += 1
                all_components_marked = False

            elif status == "NOT_CREATED":
                all_components_marked = False

            elif status != "MARKED":
                all_components_marked = False

        if assessment_type in CA_ASSESSMENT_TYPES:
            if marks_awarded is not None:
                ca_marks_earned += Decimal(str(marks_awarded))
                ca_marked_maximum += Decimal(str(maximum))
                ca_marked_count += 1

        elif assessment_type == EXAM_ASSESSMENT_TYPE:
            exam_status = status
            exam_marks = marks_awarded

        results.append({
            "assessment_type": assessment_type,
            "assessment_name": (
                assessment.get_assessment_type_display()
                if assessment
                else dict(Assessment.Type.choices).get(
                    assessment_type,
                    assessment_type,
                )
            ),
            "maximum_marks": float(maximum),
            "status": status,
            "marks_awarded": marks_awarded,
            "percentage": percentage,
            "due_date": (
                assessment.due_date.isoformat()
                if assessment and assessment.due_date
                else None
            ),
        })

    ca_maximum = sum(
        Decimal(str(Assessment.MAX_MARKS[item]))
        for item in CA_ASSESSMENT_TYPES
    )

    exam_maximum = Decimal(
        str(Assessment.MAX_MARKS[EXAM_ASSESSMENT_TYPE])
    )

    final_marks = None

    if all_components_marked:
        final_marks = ca_marks_earned + Decimal(
            str(exam_marks or 0)
        )

    is_final_result = (
        ca_marked_count == len(CA_ASSESSMENT_TYPES)
        and exam_marks is not None
    )

    if is_final_result:
        final_marks = ca_marks_earned + Decimal(str(exam_marks))

    return {
        "assessment_count": len(Assessment.MAX_MARKS),
        "created_assessment_count": len(assessments),
        "submitted_count": submitted_count,
        "marked_count": ca_marked_count + (
            1 if exam_marks is not None else 0
        ),
        "ca_marked_count": ca_marked_count,
        "awaiting_mark_count": awaiting_mark_count,
        "missed_count": missed_count,
        "not_submitted_count": not_submitted_count,
        "not_published_count": not_published_count,
        "unmarked_count": len(Assessment.MAX_MARKS) - (
            ca_marked_count + (1 if exam_marks is not None else 0)
        ),
        "assessment_completion_percentage": _percentage(
            ca_marked_count + (1 if exam_marks is not None else 0),
            len(Assessment.MAX_MARKS),
        ),
        "marks_earned": float(ca_marks_earned),
        "maximum_marks_for_marked_assessments": float(
            ca_marked_maximum
        ),
        "ca_marks_earned": float(ca_marks_earned),
        "ca_maximum_marks": float(ca_maximum),
        "ca_marked_maximum": float(ca_marked_maximum),
        "ca_performance_percentage": _percentage(
            ca_marks_earned,
            ca_marked_maximum,
        ),
        "ca_percentage_of_total": _percentage(
            ca_marks_earned,
            ca_maximum,
        ),
        "ca_completion_percentage": _percentage(
            ca_marked_count,
            len(CA_ASSESSMENT_TYPES),
        ),
        "exam_marks": exam_marks,
        "exam_maximum_marks": float(exam_maximum),
        "exam_status": exam_status,
        "final_marks": (
            float(final_marks)
            if final_marks is not None
            else None
        ),
        "is_final_result": is_final_result,
        "assessments": results,
    }


def extract_unit_features(unit_enrollment):
    """
    Return attendance and academic features for one UnitEnrollment.

    This service only reads existing records. It does not modify
    attendance, assessments, submissions or predictions.
    """

    unit_enrollment = (
        unit_enrollment.__class__.objects
        .select_related(
            "student__user",
            "offering__course",
            "offering__course_unit",
            "offering__academic_year",
            "offering__semester",
        )
        .get(pk=unit_enrollment.pk)
    )

    attendance = _attendance_summary(unit_enrollment)
    academics = _assessment_summary(unit_enrollment)

    return {
        "student": {
            "admission_number": (
                unit_enrollment.student.admission_number
            ),
            "name": (
                unit_enrollment.student.user.get_full_name()
            ),
        },
        "unit": {
            "course_code": unit_enrollment.offering.course.code,
            "course_name": unit_enrollment.offering.course.name,
            "unit_code": (
                unit_enrollment.offering.course_unit.code
            ),
            "unit_name": (
                unit_enrollment.offering.course_unit.name
            ),
            "academic_year": (
                unit_enrollment.offering.academic_year.name
            ),
            "semester": (
                unit_enrollment.offering.semester.name
            ),
            "study_year": unit_enrollment.offering.study_year,
        },
        "attendance": attendance,
        "academics": academics,
    }