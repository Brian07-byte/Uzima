from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Prefetch
from django.utils import timezone

from academics.models import Assessment, AssessmentSubmission
from attendance.models import AttendanceRecord, AttendanceSession
from risk_predictions.models import RiskFeatureSnapshot

COURSEWORK_TYPES = (
    Assessment.Type.CAT_1,
    Assessment.Type.CAT_2,
    Assessment.Type.ASSIGNMENT_1,
    Assessment.Type.ASSIGNMENT_2,
)

COURSEWORK_MAX_TOTAL = Decimal("30.00")
PASS_MARK_THRESHOLD = Decimal("50.00")
FINAL_EXAM_MAX_MARKS = Decimal("70.00")

FEATURE_KEYS = [
    "attendance_rate_pct",
    "absent_rate_pct",
    "lesson_progress_pct",
    "coursework_pct_of_30",
    "coursework_ratio_on_available",
    "missing_items",
]


def _round_two(value):
    return float(
        Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    )


def build_pre_exam_features(enrollment):
    """
    Extracts pre-exam academic features for a UnitEnrollment using only:
    1. Attendance records and completed/scheduled lessons (excluding cancelled).
    2. The four coursework items: CAT 1, CAT 2, Assignment 1, Assignment 2.

    Final Examination (EXAM) data is deliberately excluded.
    """
    offering = enrollment.offering

    records = list(
        AttendanceRecord.objects.filter(
            unit_enrollment=enrollment,
            session__offering=offering,
        )
        .exclude(session__status=AttendanceSession.Status.CANCELLED)
        .select_related("session")
    )

    total_records = len(records)
    present_count = sum(
        1 for r in records if r.status == AttendanceRecord.Status.PRESENT
    )
    late_count = sum(
        1 for r in records if r.status == AttendanceRecord.Status.LATE
    )
    excused_count = sum(
        1 for r in records if r.status == AttendanceRecord.Status.EXCUSED
    )
    absent_count = sum(
        1 for r in records if r.status == AttendanceRecord.Status.ABSENT
    )

    effective_attendance = present_count + (0.5 * late_count)
    attendance_rate_pct = (
        _round_two((effective_attendance / total_records) * 100.0)
        if total_records > 0
        else None
    )
    absent_rate_pct = (
        _round_two((absent_count / total_records) * 100.0)
        if total_records > 0
        else 0.0
    )

    completed_lessons = AttendanceSession.objects.filter(
        offering=offering,
        status=AttendanceSession.Status.COMPLETED,
    ).count()
    planned_lessons = max(int(offering.planned_lessons or 1), 1)
    lesson_progress_pct = _round_two(
        min((completed_lessons / planned_lessons) * 100.0, 100.0)
    )

    coursework_assessments = list(
        Assessment.objects.filter(
            offering=offering,
            assessment_type__in=COURSEWORK_TYPES,
        ).prefetch_related(
            Prefetch(
                "submissions",
                queryset=AssessmentSubmission.objects.filter(
                    unit_enrollment=enrollment
                ),
                to_attr="enrollment_subs",
            )
        )
    )

    earned_coursework = Decimal("0.00")
    available_max_so_far = Decimal("0.00")
    completed_items = 0
    missing_items = 0
    components = {}

    for cw in coursework_assessments:
        sub = cw.enrollment_subs[0] if cw.enrollment_subs else None
        max_pts = Decimal(str(cw.max_marks))
        if cw.is_published or (sub and sub.marks is not None):
            available_max_so_far += max_pts

        if sub and sub.marks is not None:
            marks_val = Decimal(str(sub.marks))
            earned_coursework += marks_val
            completed_items += 1
            components[cw.assessment_type] = {
                "marks": float(marks_val),
                "max_marks": float(max_pts),
            }
        else:
            missing_items += 1
            components[cw.assessment_type] = {
                "marks": None,
                "max_marks": float(max_pts),
            }

    coursework_pct_of_30 = _round_two(
        (earned_coursework / COURSEWORK_MAX_TOTAL) * Decimal("100.0")
    )
    coursework_ratio_on_available = (
        _round_two(
            (earned_coursework / available_max_so_far) * Decimal("100.0")
        )
        if available_max_so_far > 0
        else None
    )

    needed_marks_for_pass = max(
        Decimal("0.00"),
        PASS_MARK_THRESHOLD - earned_coursework,
    )
    max_possible_remaining = (
        max(Decimal("0.00"), COURSEWORK_MAX_TOTAL - available_max_so_far)
        + FINAL_EXAM_MAX_MARKS
    )

    return {
        "attendance": {
            "recorded_sessions": total_records,
            "present_count": present_count,
            "late_count": late_count,
            "excused_count": excused_count,
            "absent_count": absent_count,
            "attendance_rate_pct": attendance_rate_pct,
            "absent_rate_pct": absent_rate_pct,
            "completed_lessons": completed_lessons,
            "planned_lessons": planned_lessons,
            "lesson_progress_pct": lesson_progress_pct,
        },
        "coursework": {
            "earned_marks": float(earned_coursework),
            "max_coursework_marks": float(COURSEWORK_MAX_TOTAL),
            "coursework_pct_of_30": coursework_pct_of_30,
            "available_max_so_far": float(available_max_so_far),
            "coursework_ratio_on_available": coursework_ratio_on_available,
            "completed_items": completed_items,
            "missing_items": missing_items,
            "needed_marks_for_pass": float(needed_marks_for_pass),
            "max_possible_remaining": float(max_possible_remaining),
            "components": components,
        },
    }


def extract_flat_feature_vector(features):
    """
    Converts a structured pre-exam feature dictionary into a flat numeric
    feature list ordered by FEATURE_KEYS for scikit-learn models.
    """
    att = features.get("attendance") or {}
    cw = features.get("coursework") or {}

    return [
        float(
            att.get("attendance_rate_pct")
            if att.get("attendance_rate_pct") is not None
            else 75.0
        ),
        float(att.get("absent_rate_pct") or 0.0),
        float(att.get("lesson_progress_pct") or 0.0),
        float(cw.get("coursework_pct_of_30") or 0.0),
        float(
            cw.get("coursework_ratio_on_available")
            if cw.get("coursework_ratio_on_available") is not None
            else 50.0
        ),
        float(cw.get("missing_items") or 0.0),
    ]


def record_feature_snapshot(enrollment, features=None, captured_at=None):
    """
    Persists a RiskFeatureSnapshot when the pre-exam features change or
    no snapshot exists yet for the enrollment.
    """
    payload = features if features is not None else build_pre_exam_features(enrollment)
    latest = (
        RiskFeatureSnapshot.objects.filter(unit_enrollment=enrollment)
        .order_by("-captured_at", "-pk")
        .first()
    )
    if latest and latest.features == payload:
        return latest

    ts = captured_at or timezone.now()
    snapshot, _ = RiskFeatureSnapshot.objects.get_or_create(
        unit_enrollment=enrollment,
        captured_at=ts,
        defaults={
            "schema_version": "1",
            "features": payload,
        },
    )
    return snapshot