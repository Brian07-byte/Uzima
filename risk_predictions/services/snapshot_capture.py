
from django.utils import timezone

from risk_predictions.models import RiskFeatureSnapshot
from risk_predictions.services.feature_extraction import (
    extract_unit_features,
)


def capture_unit_feature_snapshot(unit_enrollment, captured_at=None):
    """
    Capture one daily feature snapshot for a student-unit enrollment.

    Only one snapshot is created per local calendar day.
    If a snapshot already exists for that day, it is preserved.
    """

    captured_at = captured_at or timezone.now()
    snapshot_date = timezone.localdate(captured_at)

    existing_snapshot = (
        RiskFeatureSnapshot.objects
        .filter(
            unit_enrollment=unit_enrollment,
            captured_at__date=snapshot_date,
        )
        .order_by("captured_at")
        .first()
    )

    if existing_snapshot:
        return existing_snapshot, False

    features = extract_unit_features(
        unit_enrollment=unit_enrollment,
        as_of=captured_at,
    )

    snapshot = RiskFeatureSnapshot.objects.create(
        unit_enrollment=unit_enrollment,
        captured_at=captured_at,
        schema_version="1",
        features=features,
    )

    return snapshot, True
