from django.db import transaction

from students.models import UnitEnrollment

from risk_predictions.models import (
    PredictionModelVersion,
    RiskPrediction,
)
from risk_predictions.services.feature_extraction import (
    CA_ASSESSMENT_TYPES,
    extract_unit_features,
)


PASS_MARK = 40
ATTENDANCE_REQUIREMENT = 75
RECOMMENDED_TARGET_MARK = 50
CA_MAXIMUM_MARKS = 30
EXAM_MAXIMUM_MARKS = 70

MINIMUM_MARKED_CA_COMPONENTS = 2
MINIMUM_ATTENDANCE_RECORDS = 3


def calculate_exam_readiness(academics):
    """
    Calculate what the student needs in the examination.

    The calculation uses marks actually awarded. Missing or unmarked
    assessments are not silently converted to zero.
    """

    ca_marks = float(academics.get("ca_marks_earned") or 0)
    exam_marks = academics.get("exam_marks")
    is_final = academics.get("is_final_result", False)

    required_to_pass = max(0, PASS_MARK - ca_marks)
    required_for_target = max(
        0,
        RECOMMENDED_TARGET_MARK - ca_marks,
    )

    pass_is_achievable = (
        required_to_pass <= EXAM_MAXIMUM_MARKS
    )

    target_is_achievable = (
        required_for_target <= EXAM_MAXIMUM_MARKS
    )

    if is_final:
        final_marks = float(
            academics.get("final_marks") or 0
        )

        return {
            "stage": "FINAL",
            "pass_mark": PASS_MARK,
            "ca_marks": ca_marks,
            "ca_maximum": CA_MAXIMUM_MARKS,
            "exam_marks": float(exam_marks),
            "exam_maximum": EXAM_MAXIMUM_MARKS,
            "final_marks": final_marks,
            "has_passed": final_marks >= PASS_MARK,
            "required_exam_marks": None,
            "required_exam_percentage": None,
            "recommended_exam_marks": None,
            "recommended_exam_percentage": None,
            "pass_is_achievable": final_marks >= PASS_MARK,
            "target_is_achievable": None,
            "calculation_is_provisional": False,
            "message": (
                "The final examination has been marked. "
                "This is the recorded final result."
            ),
        }

    if pass_is_achievable:
        pass_message = (
            f"The student needs at least {required_to_pass:.2f} "
            f"out of {EXAM_MAXIMUM_MARKS} examination marks "
            f"to reach {PASS_MARK}%."
        )
    else:
        pass_message = (
            "The student cannot currently reach the pass mark "
            "using the remaining examination marks alone. "
            "Review outstanding assessments and institutional "
            "reassessment policies."
        )

    if target_is_achievable:
        target_message = (
            f"Recommended examination target: "
            f"{required_for_target:.2f}/{EXAM_MAXIMUM_MARKS} "
            f"to reach an overall {RECOMMENDED_TARGET_MARK}%."
        )
    else:
        target_message = (
            "The recommended overall target is not currently "
            "achievable through the examination alone."
        )

    return {
        "stage": "PRE_EXAM",
        "pass_mark": PASS_MARK,
        "ca_marks": round(ca_marks, 2),
        "ca_maximum": CA_MAXIMUM_MARKS,
        "exam_marks": None,
        "exam_maximum": EXAM_MAXIMUM_MARKS,
        "final_marks": None,
        "has_passed": None,
        "required_exam_marks": round(required_to_pass, 2),
        "required_exam_percentage": round(
            (required_to_pass / EXAM_MAXIMUM_MARKS) * 100,
            2,
        ),
        "recommended_exam_marks": round(
            required_for_target,
            2,
        ),
        "recommended_exam_percentage": round(
            (required_for_target / EXAM_MAXIMUM_MARKS) * 100,
            2,
        ),
        "pass_is_achievable": pass_is_achievable,
        "target_is_achievable": target_is_achievable,
        "calculation_is_provisional": (
            academics.get("ca_marked_count", 0)
            < len(CA_ASSESSMENT_TYPES)
        ),
        "message": f"{pass_message} {target_message}",
    }


def get_academic_risk_score(percentage):
    """
    Return transparent risk points for continuous assessment performance.

    This is a rule-based score, not a failure probability.
    """

    if percentage < 40:
        return 40

    if percentage < 50:
        return 30

    if percentage < 60:
        return 20

    if percentage < 70:
        return 10

    return 0


def assess_baseline_risk(features):
    """
    Assess academic warning indicators using transparent rules.

    The result is a risk score from 0 to 100. It must not be
    interpreted or displayed as a probability of failure.
    """

    attendance = features["attendance"]
    academics = features["academics"]

    exam_readiness = calculate_exam_readiness(academics)

    factors = []
    recommendations = []
    score = 0

    marked_ca_count = academics.get("ca_marked_count", 0)
    attendance_count = attendance.get(
        "eligible_attendance_count",
        0,
    )

    if marked_ca_count < MINIMUM_MARKED_CA_COMPONENTS:
        return {
            "risk_level": RiskPrediction.RiskLevel.INSUFFICIENT,
            "risk_score": None,
            "contributing_factors": [
                "At least two continuous assessment components "
                "must be marked before assigning a baseline "
                "academic risk level."
            ],
            "recommendation": (
                "Continue recording and marking CATs and "
                "assignments. The available academic data is "
                "not yet sufficient for a reliable risk assessment."
            ),
            "exam_readiness": exam_readiness,
        }

    if attendance_count < MINIMUM_ATTENDANCE_RECORDS:
        return {
            "risk_level": RiskPrediction.RiskLevel.INSUFFICIENT,
            "risk_score": None,
            "contributing_factors": [
                "At least three eligible attendance records "
                "are needed before assigning a baseline "
                "academic risk level."
            ],
            "recommendation": (
                "Continue recording attendance and assessment "
                "results. More information is needed before "
                "assigning a risk level."
            ),
            "exam_readiness": exam_readiness,
        }

    # Continuous assessment performance.
    ca_performance = academics.get(
        "ca_performance_percentage"
    )

    if ca_performance is not None:
        academic_points = get_academic_risk_score(
            float(ca_performance)
        )

        score += academic_points

        if ca_performance < 60:
            factors.append(
                f"Continuous assessment performance is "
                f"{ca_performance:.2f}% of the marks assessed."
            )

            recommendations.append(
                "Meet the lecturer to review difficult CAT "
                "and assignment topics. Practise similar "
                "questions before the examination."
            )

    # Attendance requirement.
    attendance_percentage = attendance.get(
        "attendance_percentage"
    )

    if attendance_percentage is None:
        factors.append(
            "Attendance percentage is not available."
        )

        recommendations.append(
            "Ensure attendance is recorded for every completed lesson."
        )

    elif attendance_percentage < ATTENDANCE_REQUIREMENT:
        score += 30

        factors.append(
            f"Attendance is {attendance_percentage:.2f}%, "
            f"below the institutional requirement of "
            f"{ATTENDANCE_REQUIREMENT}%."
        )

        recommendations.append(
            "Attend all remaining lessons and discuss any "
            "attendance difficulties with the lecturer."
        )

    elif attendance_percentage < 85:
        score += 15

        factors.append(
            f"Attendance is {attendance_percentage:.2f}%. "
            "It is above the minimum but still needs improvement."
        )

        recommendations.append(
            "Maintain consistent attendance throughout the "
            "remaining lessons."
        )

    # Consecutive absences.
    consecutive_absences = attendance.get(
        "consecutive_absences",
        0,
    )

    if consecutive_absences >= 3:
        score += 15

        factors.append(
            f"The student has missed {consecutive_absences} "
            "consecutive eligible lessons."
        )

        recommendations.append(
            "Contact the student and agree on an attendance "
            "recovery plan."
        )

    elif consecutive_absences == 2:
        score += 8

        factors.append(
            "The student has missed two consecutive lessons."
        )

        recommendations.append(
            "Avoid further absences and catch up on missed topics."
        )

    # Recent attendance trend.
    attendance_trend = attendance.get("attendance_trend")

    if attendance_trend == "DECLINING":
        score += 10

        factors.append(
            "Recent attendance is declining."
        )

        recommendations.append(
            "Improve attendance immediately and monitor the "
            "next lessons closely."
        )

    # Missed assessments.
    missed_count = academics.get("missed_count", 0)

    if missed_count:
        missed_points = min(missed_count * 8, 16)
        score += missed_points

        factors.append(
            f"{missed_count} published assessment(s) have "
            "passed their deadlines without a recorded submission."
        )

        recommendations.append(
            "Contact the lecturer to clarify missed assessment "
            "options and complete any permitted outstanding work."
        )

    # Assessments awaiting marking.
    awaiting_mark_count = academics.get(
        "awaiting_mark_count",
        0,
    )

    if awaiting_mark_count:
        factors.append(
            f"{awaiting_mark_count} submitted assessment(s) "
            "are awaiting marks."
        )

        recommendations.append(
            "Follow up on submitted work so that academic "
            "progress can be assessed using complete marks."
        )

    # A low CA completion level is a data-quality warning.
    ca_completion = academics.get(
        "ca_completion_percentage"
    )

    if ca_completion is not None and ca_completion < 100:
        factors.append(
            "Continuous assessment results are incomplete. "
            "The current academic picture may change when "
            "remaining work is marked."
        )

    score = min(score, 100)

    if score >= 60:
        risk_level = RiskPrediction.RiskLevel.HIGH

    elif score >= 30:
        risk_level = RiskPrediction.RiskLevel.MEDIUM

    else:
        risk_level = RiskPrediction.RiskLevel.LOW

    if not factors:
        factors.append(
            "No significant warning indicators were identified "
            "from the available attendance and assessment records."
        )

    if not recommendations:
        recommendations.append(
            "Maintain the current study routine, attend lessons "
            "consistently and prepare early for the examination."
        )

    if exam_readiness["stage"] == "PRE_EXAM":
        if not exam_readiness["pass_is_achievable"]:
            recommendations.append(
                "The current continuous assessment marks leave "
                "an examination requirement above the available "
                "70 marks. Contact the academic office to review "
                "the recorded marks and applicable academic policies."
            )
        else:
            recommendations.append(
                exam_readiness["message"]
            )

    recommendation = " ".join(recommendations)

    return {
        "risk_level": risk_level,
        "risk_score": score,
        "contributing_factors": factors,
        "recommendation": recommendation,
        "exam_readiness": exam_readiness,
    }


def get_baseline_model_version():
    """Get or create the current transparent baseline model version."""

    model_version, _ = PredictionModelVersion.objects.get_or_create(
        name="Uzima Baseline Risk Rules",
        version="2.0",
        defaults={
            "algorithm": "Rule-based academic early warning",
            "description": (
                "Uses attendance, continuous assessment performance, "
                "assessment completion and attendance trends to "
                "identify students who may need academic support. "
                "The risk score is not a calibrated probability "
                "of failure."
            ),
            "is_active": True,
        },
    )

    return model_version


@transaction.atomic
def generate_unit_risk_prediction(unit_enrollment):
    """
    Generate a current prediction for one student in one unit.

    An unchanged snapshot does not create a duplicate history record.
    A changed snapshot creates a new prediction for audit history.
    """

    unit_enrollment = (
        UnitEnrollment.objects.select_related(
            "student",
            "offering",
        )
        .get(pk=unit_enrollment.pk)
    )

    features = extract_unit_features(unit_enrollment)
    assessment = assess_baseline_risk(features)

    feature_snapshot = {
        **features,
        "risk_score": assessment["risk_score"],
        "attendance_requirement": ATTENDANCE_REQUIREMENT,
        "pass_mark": PASS_MARK,
        "exam_readiness": assessment["exam_readiness"],
    }

    latest_prediction = (
        RiskPrediction.objects.filter(
            unit_enrollment=unit_enrollment,
        )
        .order_by("-generated_at", "-pk")
        .first()
    )

    if (
        latest_prediction
        and latest_prediction.prediction_method
        == RiskPrediction.Method.BASELINE
        and latest_prediction.feature_snapshot == feature_snapshot
        and latest_prediction.risk_level == assessment["risk_level"]
        and latest_prediction.contributing_factors
        == assessment["contributing_factors"]
        and latest_prediction.recommendation
        == assessment["recommendation"]
    ):
        return latest_prediction

    prediction = RiskPrediction(
        unit_enrollment=unit_enrollment,
        model_version=get_baseline_model_version(),
        risk_level=assessment["risk_level"],
        risk_probability=None,
        prediction_method=RiskPrediction.Method.BASELINE,
        feature_snapshot=feature_snapshot,
        contributing_factors=assessment["contributing_factors"],
        recommendation=assessment["recommendation"],
    )

    prediction.full_clean()
    prediction.save()

    return prediction


@transaction.atomic
def generate_offering_risk_predictions(offering):
    """
    Generate current predictions for active student enrollments
    in one course-unit offering.
    """

    enrollments = UnitEnrollment.objects.filter(
        offering=offering,
        status=UnitEnrollment.Status.ACTIVE,
    ).select_related(
        "student",
        "offering",
    )

    predictions = []

    for enrollment in enrollments:
        prediction = generate_unit_risk_prediction(enrollment)
        predictions.append(prediction)

    return predictions