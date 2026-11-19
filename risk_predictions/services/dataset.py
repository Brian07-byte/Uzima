
from datetime import date, datetime
from decimal import Decimal
import math

import pandas as pd

from django.utils import timezone

from academics.models import Assessment, AssessmentSubmission
from risk_predictions.models import RiskFeatureSnapshot


PASS_MARK = Decimal("40")
SUPPORTED_SCHEMA_VERSION = "1"

COURSEWORK_TYPES = (
    Assessment.Type.CAT_1,
    Assessment.Type.CAT_2,
    Assessment.Type.ASSIGNMENT_1,
    Assessment.Type.ASSIGNMENT_2,
)

REQUIRED_ASSESSMENT_TYPES = (
    Assessment.Type.CAT_1,
    Assessment.Type.CAT_2,
    Assessment.Type.ASSIGNMENT_1,
    Assessment.Type.ASSIGNMENT_2,
    Assessment.Type.EXAM,
)

COMPONENT_STATUSES = (
    "MARKED",
    "SUBMITTED_AWAITING_MARK",
    "MISSED",
    "NOT_DUE",
    "NOT_PUBLISHED",
    "PUBLICATION_TIME_UNKNOWN",
    "NO_DEADLINE",
    "NOT_CREATED",
)

ATTENDANCE_FEATURES = (
    "completed_lessons",
    "recorded_lessons",
    "missing_attendance_records",
    "present_count",
    "late_count",
    "absent_count",
    "excused_count",
    "attended_lessons",
    "eligible_lessons",
    "attendance_percentage",
    "recorded_attendance_percentage",
    "attendance_coverage_percentage",
    "recent_attendance_percentage",
    "previous_attendance_percentage",
    "consecutive_absences",
)

COURSEWORK_FEATURES = (
    "coursework_earned_marks",
    "coursework_maximum",
    "coursework_percentage_of_total",
    "marked_coursework_percentage",
    "coursework_completion_percentage",
    "coursework_marked_count",
    "coursework_submitted_count",
    "coursework_missed_count",
    "coursework_published_count",
    "coursework_published_maximum",
    "missing_assessment_count",
)

COMPONENT_NAMES = (
    "CAT1",
    "CAT2",
    "ASSIGNMENT1",
    "ASSIGNMENT2",
)

TREND_VALUES = {
    "DECLINING": -1,
    "STABLE": 0,
    "IMPROVING": 1,
}


def _number(value, default=0):
    """Convert a feature value to a finite numeric value."""

    if value is None or value == "":
        return default

    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(
            f"Invalid numeric feature value: {value}"
        )

    if not math.isfinite(number):
        raise ValueError(
            f"Non-finite numeric feature value: {value}"
        )

    return number


def _make_aware(value):
    """Normalize a datetime to an aware datetime."""

    if timezone.is_naive(value):
        return timezone.make_aware(
            value,
            timezone.get_current_timezone(),
        )

    return value


def _flatten_features(features):
    """
    Convert nested attendance and coursework features into fixed
    numeric columns suitable for machine learning.

    Exam marks and final grades are deliberately excluded.
    """

    if not isinstance(features, dict):
        raise ValueError(
            "Snapshot features must be a dictionary."
        )

    attendance = features.get("attendance")
    coursework = features.get("coursework")

    if not isinstance(attendance, dict):
        raise ValueError(
            "Snapshot has no valid attendance section."
        )

    if not isinstance(coursework, dict):
        raise ValueError(
            "Snapshot has no valid coursework section."
        )

    flattened = {}

    for feature_name in ATTENDANCE_FEATURES:
        if feature_name not in attendance:
            raise ValueError(
                f"Missing attendance feature: {feature_name}"
            )

        flattened[f"attendance_{feature_name}"] = _number(
            attendance[feature_name]
        )

    if "attendance_trend" not in attendance:
        raise ValueError(
            "Missing attendance trend."
        )

    trend = str(
        attendance["attendance_trend"]
    ).upper()

    if trend not in TREND_VALUES:
        raise ValueError(
            f"Unsupported attendance trend value: {trend}"
        )

    flattened["attendance_trend"] = TREND_VALUES[trend]

    for feature_name in COURSEWORK_FEATURES:
        if feature_name not in coursework:
            raise ValueError(
                f"Missing coursework feature: {feature_name}"
            )

        flattened[f"coursework_{feature_name}"] = _number(
            coursework[feature_name]
        )

    components = coursework.get("components")

    if not isinstance(components, dict):
        raise ValueError(
            "Snapshot has no valid coursework components."
        )

    for component_name in COMPONENT_NAMES:
        component = components.get(component_name)

        if not isinstance(component, dict):
            raise ValueError(
                f"Missing coursework component: {component_name}"
            )

        if "status" not in component:
            raise ValueError(
                f"Missing status for {component_name}."
            )

        status = str(component["status"]).upper()

        if status not in COMPONENT_STATUSES:
            raise ValueError(
                f"Unsupported status for {component_name}: {status}"
            )

        for possible_status in COMPONENT_STATUSES:
            column_name = (
                f"{component_name.lower()}_status_"
                f"{possible_status.lower()}"
            )

            flattened[column_name] = int(
                status == possible_status
            )

        flattened[
            f"{component_name.lower()}_marks"
        ] = _number(
            component.get("marks")
        )

    return flattened


def _is_before_deadline(captured_at, due_date):
    """
    Check that a snapshot was captured before the examination deadline.
    """

    if due_date is None:
        return False

    captured_at = _make_aware(captured_at)

    if isinstance(due_date, datetime):
        due_date = _make_aware(due_date)
        return captured_at < due_date

    if isinstance(due_date, date):
        return captured_at.date() < due_date

    return False


def _get_final_outcome(unit_enrollment):
    """
    Return a verified final outcome only when all five assessments
    have valid marks and reliable marking timestamps.

    The final result becomes available at the latest marking timestamp.
    """

    assessments = list(
        Assessment.objects.filter(
            offering=unit_enrollment.offering,
            assessment_type__in=REQUIRED_ASSESSMENT_TYPES,
        )
    )

    assessment_by_type = {
        assessment.assessment_type: assessment
        for assessment in assessments
    }

    if len(assessment_by_type) != len(REQUIRED_ASSESSMENT_TYPES):
        return None, "incomplete_assessments"

    total_marks = Decimal("0.00")
    total_maximum = Decimal("0.00")
    marking_times = []

    for assessment_type in REQUIRED_ASSESSMENT_TYPES:
        assessment = assessment_by_type.get(assessment_type)

        if assessment is None:
            return None, "incomplete_assessments"

        submission = AssessmentSubmission.objects.filter(
            assessment=assessment,
            unit_enrollment=unit_enrollment,
        ).first()

        if submission is None:
            return None, "incomplete_submissions"

        if submission.marks is None:
            return None, "unmarked_assessments"

        if submission.marked_at is None:
            return None, "missing_marking_timestamp"

        marks = Decimal(str(submission.marks))
        maximum = Decimal(str(assessment.max_marks))

        if (
            not marks.is_finite()
            or marks < Decimal("0")
            or marks > maximum
        ):
            return None, "invalid_final_result"

        total_marks += marks
        total_maximum += maximum
        marking_times.append(
            _make_aware(submission.marked_at)
        )

    if total_maximum <= 0:
        return None, "invalid_final_result"

    final_percentage = (
        total_marks / total_maximum
    ) * Decimal("100")

    return {
        "final_percentage": final_percentage,
        "failed": int(final_percentage < PASS_MARK),
        "result_available_at": max(marking_times),
        "total_marks": total_marks,
        "total_maximum": total_maximum,
    }, None


def _validate_coursework_publication_history(
    unit_enrollment,
    captured_at,
):
    """
    Confirm that every coursework assessment has a trustworthy
    publication timestamp.

    A publication timestamp later than captured_at is valid:
    it proves the assessment had not yet been published when
    that snapshot was captured.

    A NULL publication timestamp is not reliable historical evidence.
    """

    assessments = {
        assessment.assessment_type: assessment
        for assessment in Assessment.objects.filter(
            offering=unit_enrollment.offering,
            assessment_type__in=COURSEWORK_TYPES,
        )
    }

    for assessment_type in COURSEWORK_TYPES:
        assessment = assessments.get(assessment_type)

        if assessment is None:
            return False, "missing_coursework_assessment"

        if assessment.published_at is None:
            return False, "missing_coursework_publication_timestamp"

        published_at = _make_aware(
            assessment.published_at
        )

        # Both possibilities are valid:
        # published_at <= captured_at: already published.
        # published_at > captured_at: not yet published.
        #
        # The timestamp establishes which situation applied.

    return True, None


def build_training_dataset():
    """
    Build a point-in-time training dataset from RiskFeatureSnapshot.

    One latest eligible snapshot is selected per unit enrollment.

    Features contain only attendance and coursework information.
    The final examination result is used exclusively as the target.
    """

    summary = {
        "snapshots_examined": 0,
        "eligible_examples": 0,
        "excluded_no_final_result": 0,
        "excluded_incomplete_assessments": 0,
        "excluded_incomplete_submissions": 0,
        "excluded_unmarked_assessments": 0,
        "excluded_missing_marking_timestamp": 0,
        "excluded_invalid_final_result": 0,
        "excluded_missing_exam_date": 0,
        "excluded_exam_created_after_snapshot": 0,
        "excluded_snapshot_after_exam": 0,
        "excluded_snapshot_after_result": 0,
        "excluded_missing_coursework_assessment": 0,
        "excluded_missing_coursework_publication_timestamp": 0,
        "excluded_unsupported_schema": 0,
        "excluded_invalid_snapshot": 0,
        "additional_snapshots_not_selected": 0,
        "passed_examples": 0,
        "failed_examples": 0,
        "feature_count": 0,
    }

    snapshots = RiskFeatureSnapshot.objects.select_related(
        "unit_enrollment",
        "unit_enrollment__student",
        "unit_enrollment__offering",
        "unit_enrollment__offering__course_unit",
    ).order_by(
        "unit_enrollment_id",
        "-captured_at",
        "-id",
    )

    selected_enrollments = set()
    rows = []

    for snapshot in snapshots.iterator():
        summary["snapshots_examined"] += 1

        enrollment = snapshot.unit_enrollment
        enrollment_id = enrollment.pk

        if enrollment_id in selected_enrollments:
            summary["additional_snapshots_not_selected"] += 1
            continue

        # Only use snapshots produced by the supported extractor.
        if snapshot.schema_version != SUPPORTED_SCHEMA_VERSION:
            summary["excluded_unsupported_schema"] += 1
            continue

        captured_at = _make_aware(
            snapshot.captured_at
        )

        # Validate the final outcome.
        outcome, reason = _get_final_outcome(enrollment)

        if outcome is None:
            reason_counters = {
                "incomplete_assessments":
                    "excluded_incomplete_assessments",
                "incomplete_submissions":
                    "excluded_incomplete_submissions",
                "unmarked_assessments":
                    "excluded_unmarked_assessments",
                "missing_marking_timestamp":
                    "excluded_missing_marking_timestamp",
                "invalid_final_result":
                    "excluded_invalid_final_result",
            }

            counter = reason_counters.get(
                reason,
                "excluded_no_final_result",
            )

            summary[counter] += 1
            continue

        # An example must have reliable coursework publication history.
        publication_valid, publication_reason = (
            _validate_coursework_publication_history(
                enrollment,
                captured_at,
            )
        )

        if not publication_valid:
            if publication_reason == "missing_coursework_assessment":
                summary[
                    "excluded_missing_coursework_assessment"
                ] += 1
            else:
                summary[
                    "excluded_missing_coursework_publication_timestamp"
                ] += 1

            continue

        # The final examination must exist and have a deadline.
        exam = Assessment.objects.filter(
            offering=enrollment.offering,
            assessment_type=Assessment.Type.EXAM,
        ).first()

        if exam is None or exam.due_date is None:
            summary["excluded_missing_exam_date"] += 1
            continue

        # The exam must already have been created when the snapshot
        # was captured. Otherwise its deadline was not yet established.
        exam_created_at = _make_aware(exam.created_at)

        if exam_created_at > captured_at:
            summary[
                "excluded_exam_created_after_snapshot"
            ] += 1
            continue

        # The snapshot must precede the examination deadline.
        if not _is_before_deadline(
            captured_at,
            exam.due_date,
        ):
            summary["excluded_snapshot_after_exam"] += 1
            continue

        # The snapshot must also precede availability of the final result.
        if captured_at >= outcome["result_available_at"]:
            summary["excluded_snapshot_after_result"] += 1
            continue

        # Convert nested features into the fixed ML feature schema.
        try:
            feature_values = _flatten_features(
                snapshot.features
            )
        except (TypeError, ValueError):
            summary["excluded_invalid_snapshot"] += 1
            continue

        row = {
            "unit_enrollment_id": enrollment_id,
            "student_id": enrollment.student_id,
            "snapshot_id": snapshot.pk,
            "snapshot_at": captured_at,
            "final_percentage": float(
                outcome["final_percentage"]
            ),
            "failed": outcome["failed"],
            **feature_values,
        }

        rows.append(row)
        selected_enrollments.add(enrollment_id)

        summary["eligible_examples"] += 1

        if outcome["failed"]:
            summary["failed_examples"] += 1
        else:
            summary["passed_examples"] += 1

    feature_columns = (
        [
            f"attendance_{name}"
            for name in ATTENDANCE_FEATURES
        ]
        + ["attendance_trend"]
        + [
            f"coursework_{name}"
            for name in COURSEWORK_FEATURES
        ]
        + [
            f"{component.lower()}_status_{status.lower()}"
            for component in COMPONENT_NAMES
            for status in COMPONENT_STATUSES
        ]
        + [
            f"{component.lower()}_marks"
            for component in COMPONENT_NAMES
        ]
    )

    summary["feature_count"] = len(feature_columns)

    dataframe_columns = [
        "unit_enrollment_id",
        "student_id",
        "snapshot_id",
        "snapshot_at",
        "final_percentage",
        "failed",
        *feature_columns,
    ]

    dataframe = pd.DataFrame(
        rows,
        columns=dataframe_columns,
    )

    return {
        "dataframe": dataframe,
        "summary": summary,
        "feature_columns": feature_columns,
    }
