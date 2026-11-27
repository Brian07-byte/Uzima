from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from django.conf import settings

from risk_predictions.models import PredictionModelVersion, RiskPrediction
from students.models import UnitEnrollment

from .features import (
    FEATURE_KEYS,
    build_pre_exam_features,
    extract_flat_feature_vector,
    record_feature_snapshot,
)


def _quantize_pct(value):
    return Decimal(str(value)).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )


def _load_active_ml_model():
    active_version = (
        PredictionModelVersion.objects.filter(
            status=PredictionModelVersion.Status.ACTIVE,
        )
        .order_by("-trained_at", "-created_at")
        .first()
    )
    if not active_version or not active_version.model_file:
        return None, None

    model_path = Path(active_version.model_file)
    if not model_path.is_absolute():
        base_dir = Path(getattr(settings, "BASE_DIR", "."))
        model_path = base_dir / model_path

    if not model_path.exists():
        return active_version, None

    try:
        import joblib

        estimator = joblib.load(model_path)
        return active_version, estimator
    except Exception:
        return active_version, None


def _build_factors_and_recommendation(features, has_attendance, has_coursework, prob_decimal):
    att = features["attendance"]
    cw = features["coursework"]
    att_pct = att["attendance_rate_pct"] if has_attendance else 75.0
    cw_ratio = (
        cw["coursework_ratio_on_available"]
        if cw["coursework_ratio_on_available"] is not None
        else 50.0
    )
    needed_marks = cw["needed_marks_for_pass"]

    factors = []
    if has_attendance and att_pct < 75.0:
        factors.append(
            f"Attendance at {att_pct:.1f}% "
            f"({att['present_count']}/{att['recorded_sessions']} sessions present)"
        )
    if has_coursework and cw_ratio < 50.0:
        factors.append(
            f"Coursework at {cw['earned_marks']:.1f}/{cw['max_coursework_marks']:.0f} "
            f"({cw_ratio:.1f}% of graded coursework)"
        )
    if cw["missing_items"] > 0 and att["lesson_progress_pct"] >= 40.0:
        factors.append(
            f"{cw['missing_items']} coursework component(s) not yet marked"
        )
    if needed_marks > 40.0:
        factors.append(
            f"Needs {needed_marks:.1f} more marks across remaining work and final exam to reach 50"
        )

    if not factors:
        factors.append("Attendance and coursework performance are currently on track.")

    if prob_decimal >= Decimal("65.00"):
        level = RiskPrediction.RiskLevel.HIGH
        recommendation = (
            "Teacher intervention needed before the final exam: schedule academic consultation, "
            "follow up on missed classes, and assign targeted coursework catch-up."
        )
    elif prob_decimal >= Decimal("35.00"):
        level = RiskPrediction.RiskLevel.MEDIUM
        recommendation = (
            "Monitor closely before the exam: review recent CAT/assignment gaps and reinforce "
            "regular lesson attendance."
        )
    else:
        level = RiskPrediction.RiskLevel.LOW
        recommendation = (
            "Maintain steady attendance and complete remaining coursework ahead of the final exam."
        )

    return level, factors, recommendation


def evaluate_pre_exam_risk(enrollment, save_snapshot=True):
    """
    Evaluates pre-exam failure risk strictly from attendance and the 4 coursework
    items (CAT 1, CAT 2, Assignment 1, Assignment 2). Avoids creating a duplicate
    RiskPrediction row when the latest prediction has the identical feature snapshot
    and method.
    """
    features = build_pre_exam_features(enrollment)
    if save_snapshot:
        record_feature_snapshot(enrollment, features=features)

    latest_pred = (
        RiskPrediction.objects.filter(unit_enrollment=enrollment)
        .order_by("-generated_at", "-pk")
        .first()
    )

    att = features["attendance"]
    cw = features["coursework"]
    has_attendance = att["attendance_rate_pct"] is not None
    has_coursework = cw["completed_items"] > 0

    if not has_attendance and not has_coursework:
        if (
            latest_pred
            and latest_pred.risk_level == RiskPrediction.RiskLevel.INSUFFICIENT
            and latest_pred.feature_snapshot == features
        ):
            return latest_pred

        return RiskPrediction.objects.create(
            unit_enrollment=enrollment,
            model_version=None,
            risk_level=RiskPrediction.RiskLevel.INSUFFICIENT,
            risk_probability=None,
            prediction_method=RiskPrediction.Method.BASELINE,
            feature_snapshot=features,
            contributing_factors=[
                "No attendance records or coursework marks recorded yet."
            ],
            recommendation=(
                "Record lesson attendance and initial coursework (CAT 1 or Assignment 1) "
                "to enable early pre-exam risk detection."
            ),
        )

    att_pct = att["attendance_rate_pct"] if has_attendance else 75.0
    cw_ratio = (
        cw["coursework_ratio_on_available"]
        if cw["coursework_ratio_on_available"] is not None
        else 50.0
    )
    needed_marks = cw["needed_marks_for_pass"]

    active_version, estimator = _load_active_ml_model()
    method = RiskPrediction.Method.BASELINE
    raw_prob = None

    if active_version and estimator is not None:
        ordered_keys = active_version.feature_names or FEATURE_KEYS
        if ordered_keys == FEATURE_KEYS:
            vector = extract_flat_feature_vector(features)
        else:
            flat_map = {**att, **cw}
            vector = [float(flat_map.get(k) or 0.0) for k in ordered_keys]

        try:
            if hasattr(estimator, "predict_proba"):
                prob_fail = float(estimator.predict_proba([vector])[0][1]) * 100.0
            else:
                pred = float(estimator.predict([vector])[0])
                prob_fail = 80.0 if pred >= 0.5 else 20.0
            raw_prob = max(0.0, min(100.0, prob_fail))
            method = RiskPrediction.Method.ML
        except Exception:
            raw_prob = None

    if raw_prob is None:
        att_deficit = max(0.0, 75.0 - att_pct) * 0.75
        cw_deficit = max(0.0, 60.0 - cw_ratio) * 0.85
        exam_pressure = max(0.0, (needed_marks - 35.0) * 1.1)
        raw_prob = max(
            5.0,
            min(95.0, 15.0 + att_deficit + cw_deficit + exam_pressure),
        )

    prob_decimal = _quantize_pct(raw_prob)
    level, factors, recommendation = _build_factors_and_recommendation(
        features=features,
        has_attendance=has_attendance,
        has_coursework=has_coursework,
        prob_decimal=prob_decimal,
    )

    used_version = active_version if method == RiskPrediction.Method.ML else None
    if (
        latest_pred
        and latest_pred.prediction_method == method
        and latest_pred.model_version_id == (used_version.pk if used_version else None)
        and latest_pred.risk_level == level
        and latest_pred.risk_probability == prob_decimal
        and latest_pred.feature_snapshot == features
    ):
        return latest_pred

    return RiskPrediction.objects.create(
        unit_enrollment=enrollment,
        model_version=used_version,
        risk_level=level,
        risk_probability=prob_decimal,
        prediction_method=method,
        feature_snapshot=features,
        contributing_factors=factors,
        recommendation=recommendation,
    )


def generate_unit_risk_prediction(enrollment, save_snapshot=True):
    """Alias expected by dashboard and service callers."""
    return evaluate_pre_exam_risk(enrollment, save_snapshot=save_snapshot)


def refresh_offering_risk_predictions(offering):
    enrollments = UnitEnrollment.objects.filter(
        offering=offering,
        status=UnitEnrollment.Status.ACTIVE,
    ).select_related("student__user", "offering__course_unit")

    predictions = []
    for enrollment in enrollments:
        predictions.append(evaluate_pre_exam_risk(enrollment, save_snapshot=True))
    return predictions
