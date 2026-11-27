from risk_predictions.models import (
    PredictionModelVersion,
    RiskIntervention,
    RiskPrediction,
)
from students.models import UnitEnrollment
from teachers.models import TeachingAssignment

from .prediction_engine import evaluate_pre_exam_risk


def _latest_predictions_by_enrollment(enrollment_ids):
    latest = {}
    qs = (
        RiskPrediction.objects.filter(unit_enrollment_id__in=enrollment_ids)
        .select_related(
            "unit_enrollment__student__user",
            "unit_enrollment__offering__course_unit",
            "unit_enrollment__offering__course",
            "unit_enrollment__offering__semester",
            "unit_enrollment__offering__academic_year",
            "model_version",
        )
        .prefetch_related("interventions")
        .order_by("-generated_at", "-pk")
    )
    for pred in qs:
        if pred.unit_enrollment_id not in latest:
            latest[pred.unit_enrollment_id] = pred
    return latest


def get_teacher_risk_dashboard_data(teacher, offering_id=None):
    """
    Returns pre-exam risk items for students in units assigned to `teacher`,
    sorted by risk probability so teachers see who needs intervention first.
    """
    assignments = (
        TeachingAssignment.objects.filter(
            teacher=teacher,
            teacher__is_active=True,
            offering__is_active=True,
        )
        .select_related(
            "offering__course_unit",
            "offering__course",
            "offering__semester",
            "offering__academic_year",
        )
        .order_by("offering__course_unit__code", "offering__course_unit__name")
    )

    offerings = [assignment.offering for assignment in assignments]
    if offering_id:
        offerings = [o for o in offerings if str(o.pk) == str(offering_id)]

    offering_ids = [o.pk for o in offerings]
    enrollments = list(
        UnitEnrollment.objects.filter(
            offering_id__in=offering_ids,
            status=UnitEnrollment.Status.ACTIVE,
        ).select_related(
            "student__user",
            "offering__course_unit",
            "offering__course",
            "offering__semester",
            "offering__academic_year",
        )
    )

    latest_map = _latest_predictions_by_enrollment([e.pk for e in enrollments])
    at_risk_items = []
    all_items = []

    for enrollment in enrollments:
        pred = latest_map.get(enrollment.pk) or evaluate_pre_exam_risk(
            enrollment,
            save_snapshot=False,
        )
        open_interventions = [
            iv
            for iv in pred.interventions.all()
            if iv.status
            in (
                RiskIntervention.Status.OPEN,
                RiskIntervention.Status.IN_PROGRESS,
            )
        ]
        needs_intervention = pred.risk_level in (
            RiskPrediction.RiskLevel.HIGH,
            RiskPrediction.RiskLevel.MEDIUM,
        )
        snapshot = pred.feature_snapshot or {}
        row = {
            "enrollment": enrollment,
            "student": enrollment.student,
            "offering": enrollment.offering,
            "prediction": pred,
            "attendance": snapshot.get("attendance") or {},
            "coursework": snapshot.get("coursework") or {},
            "needs_intervention": needs_intervention,
            "open_interventions": open_interventions,
        }
        all_items.append(row)
        if needs_intervention:
            at_risk_items.append(row)

    at_risk_items.sort(
        key=lambda r: (
            0 if r["prediction"].risk_level == RiskPrediction.RiskLevel.HIGH else 1,
            -float(r["prediction"].risk_probability or 0.0),
        )
    )

    return {
        "offerings": offerings,
        "at_risk_items": at_risk_items,
        "all_items": all_items,
        "high_count": sum(
            1
            for r in all_items
            if r["prediction"].risk_level == RiskPrediction.RiskLevel.HIGH
        ),
        "medium_count": sum(
            1
            for r in all_items
            if r["prediction"].risk_level == RiskPrediction.RiskLevel.MEDIUM
        ),
        "low_count": sum(
            1
            for r in all_items
            if r["prediction"].risk_level == RiskPrediction.RiskLevel.LOW
        ),
        "insufficient_count": sum(
            1
            for r in all_items
            if r["prediction"].risk_level == RiskPrediction.RiskLevel.INSUFFICIENT
        ),
    }


def get_student_risk_dashboard_data(student):
    """
    Returns each active course unit for `student` along with its latest
    pre-exam risk status, contributing factors, and guidance.
    """
    enrollments = list(
        UnitEnrollment.objects.filter(
            student=student,
            status=UnitEnrollment.Status.ACTIVE,
            offering__is_active=True,
        )
        .select_related(
            "offering__course_unit",
            "offering__course",
            "offering__semester",
            "offering__academic_year",
        )
        .order_by("offering__course_unit__code", "offering__course_unit__name")
    )

    latest_map = _latest_predictions_by_enrollment([e.pk for e in enrollments])
    unit_rows = []
    at_risk_units = []

    for enrollment in enrollments:
        pred = latest_map.get(enrollment.pk) or evaluate_pre_exam_risk(
            enrollment,
            save_snapshot=False,
        )
        is_at_risk = pred.risk_level in (
            RiskPrediction.RiskLevel.HIGH,
            RiskPrediction.RiskLevel.MEDIUM,
        )
        snapshot = pred.feature_snapshot or {}
        row = {
            "enrollment": enrollment,
            "offering": enrollment.offering,
            "prediction": pred,
            "attendance": snapshot.get("attendance") or {},
            "coursework": snapshot.get("coursework") or {},
            "is_at_risk": is_at_risk,
        }
        unit_rows.append(row)
        if is_at_risk:
            at_risk_units.append(row)

    return {
        "unit_rows": unit_rows,
        "at_risk_units": at_risk_units,
        "at_risk_count": len(at_risk_units),
    }


def get_admin_risk_summary_data():
    """
    Returns an institution-wide pre-exam risk summary across active unit
    enrollments, broken down by course unit offering and active ML model state.
    """
    active_enrollments = list(
        UnitEnrollment.objects.filter(
            status=UnitEnrollment.Status.ACTIVE,
            offering__is_active=True,
        ).select_related(
            "student__user",
            "offering__course_unit",
            "offering__course",
        )
    )
    latest_map = _latest_predictions_by_enrollment(
        [e.pk for e in active_enrollments]
    )

    counts = {
        RiskPrediction.RiskLevel.HIGH: 0,
        RiskPrediction.RiskLevel.MEDIUM: 0,
        RiskPrediction.RiskLevel.LOW: 0,
        RiskPrediction.RiskLevel.INSUFFICIENT: 0,
    }
    unit_breakdown = {}

    for enrollment in active_enrollments:
        pred = latest_map.get(enrollment.pk)
        level = pred.risk_level if pred else RiskPrediction.RiskLevel.INSUFFICIENT
        counts[level] = counts.get(level, 0) + 1

        off = enrollment.offering
        bucket = unit_breakdown.setdefault(
            off.pk,
            {
                "offering": off,
                "total": 0,
                "high": 0,
                "medium": 0,
                "low": 0,
                "insufficient": 0,
            },
        )
        bucket["total"] += 1
        if level == RiskPrediction.RiskLevel.HIGH:
            bucket["high"] += 1
        elif level == RiskPrediction.RiskLevel.MEDIUM:
            bucket["medium"] += 1
        elif level == RiskPrediction.RiskLevel.LOW:
            bucket["low"] += 1
        else:
            bucket["insufficient"] += 1

    active_model = (
        PredictionModelVersion.objects.filter(
            status=PredictionModelVersion.Status.ACTIVE,
        )
        .order_by("-trained_at", "-created_at")
        .first()
    )

    open_interventions_count = RiskIntervention.objects.filter(
        status__in=(
            RiskIntervention.Status.OPEN,
            RiskIntervention.Status.IN_PROGRESS,
        )
    ).count()

    return {
        "total_enrollments": len(active_enrollments),
        "high_risk_count": counts[RiskPrediction.RiskLevel.HIGH],
        "medium_risk_count": counts[RiskPrediction.RiskLevel.MEDIUM],
        "low_risk_count": counts[RiskPrediction.RiskLevel.LOW],
        "insufficient_count": counts[RiskPrediction.RiskLevel.INSUFFICIENT],
        "open_interventions_count": open_interventions_count,
        "active_model": active_model,
        "unit_rows": sorted(
            unit_breakdown.values(),
            key=lambda u: (-u["high"], -u["medium"], u["offering"].course_unit.code),
        ),
    }
