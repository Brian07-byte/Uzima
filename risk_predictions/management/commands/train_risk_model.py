from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from academics.models import Assessment, AssessmentSubmission
from academics.services import calculate_unit_grade
from risk_predictions.models import PredictionModelVersion
from risk_predictions.services import (
    COURSEWORK_TYPES,
    FEATURE_KEYS,
    build_pre_exam_features,
    extract_flat_feature_vector,
)
from students.models import UnitEnrollment


def _has_exam_mark(enrollment):
    return AssessmentSubmission.objects.filter(
        unit_enrollment=enrollment,
        assessment__offering=enrollment.offering,
        assessment__assessment_type=Assessment.Type.EXAM,
        marks__isnull=False,
    ).exists()


def _label_from_outcome(enrollment, pass_mark=Decimal("50.00")):
    """
    Returns 1 (at-risk / failed) or 0 (passed) when exam or coursework
    data is available. Returns None if no attendance or coursework exists yet.
    """
    grade_info = calculate_unit_grade(enrollment)
    total_marks = grade_info.get("total_marks")
    if total_marks is not None and _has_exam_mark(enrollment):
        return 1 if Decimal(str(total_marks)) < pass_mark else 0

    payload = build_pre_exam_features(enrollment)
    att_pct = payload["attendance"]["attendance_rate_pct"]
    cw_pct = payload["coursework"]["coursework_pct_of_30"]
    has_any_cw = AssessmentSubmission.objects.filter(
        unit_enrollment=enrollment,
        assessment__offering=enrollment.offering,
        assessment__assessment_type__in=COURSEWORK_TYPES,
        marks__isnull=False,
    ).exists()

    if att_pct is None and not has_any_cw:
        return None

    low_att = att_pct is not None and att_pct < 65.0
    low_cw = has_any_cw and cw_pct < 40.0
    return 1 if (low_att or low_cw) else 0


class Command(BaseCommand):
    help = (
        "Train and register a pre-exam student risk model using "
        "attendance and coursework features."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--model-version",
            type=str,
            default=timezone.localdate().strftime("v%Y.%m.%d"),
            help="Model version string (e.g., v1.0).",
        )
        parser.add_argument(
            "--name",
            type=str,
            default="PreExamRiskModel",
            help="Model name in PredictionModelVersion.",
        )
        parser.add_argument(
            "--pass-mark",
            type=float,
            default=50.0,
            help="Passing total mark out of 100 (default: 50.0).",
        )

    def handle(self, *args, **options):
        name = options["name"]
        version = options["model_version"]
        pass_mark = Decimal(str(options["pass_mark"]))

        enrollments = UnitEnrollment.objects.select_related(
            "student__user",
            "offering__course_unit",
            "offering__course",
        )

        X_rows = []
        y_rows = []

        for enrollment in enrollments.iterator():
            label = _label_from_outcome(enrollment, pass_mark=pass_mark)
            if label is None:
                continue
            features = build_pre_exam_features(enrollment)
            X_rows.append(extract_flat_feature_vector(features))
            y_rows.append(label)

        total_records = len(X_rows)
        failed_records = sum(y_rows)
        passed_records = total_records - failed_records

        if total_records < 10 or len(set(y_rows)) < 2:
            self.stdout.write(
                self.style.WARNING(
                    f"Only {total_records} labeled records with "
                    f"{len(set(y_rows))} class(es) found. "
                    "Skipping ML fit; the risk engine will use the "
                    "pre-exam baseline until more labeled data is available."
                )
            )
            return

        try:
            import joblib
            from sklearn.ensemble import RandomForestClassifier
            from sklearn.metrics import (
                accuracy_score,
                f1_score,
                precision_score,
                recall_score,
            )
            from sklearn.model_selection import train_test_split
            from sklearn.pipeline import Pipeline
            from sklearn.preprocessing import StandardScaler
        except ImportError as exc:
            self.stdout.write(
                self.style.ERROR(
                    f"Missing ML dependency (scikit-learn / joblib): {exc}"
                )
            )
            return

        model_version, _ = PredictionModelVersion.objects.update_or_create(
            name=name,
            version=version,
            defaults={
                "algorithm": "StandardScaler + RandomForestClassifier",
                "description": (
                    "Pre-exam risk classifier trained on attendance and "
                    "coursework features (CAT 1, CAT 2, Assignment 1, Assignment 2)."
                ),
                "status": PredictionModelVersion.Status.TRAINING,
                "training_records": total_records,
                "passed_records": passed_records,
                "failed_records": failed_records,
                "feature_names": FEATURE_KEYS,
            },
        )

        try:
            test_size = 0.25 if total_records >= 20 else 0.2
            stratify_target = (
                y_rows if min(passed_records, failed_records) >= 2 else None
            )
            X_train, X_test, y_train, y_test = train_test_split(
                X_rows,
                y_rows,
                test_size=test_size,
                random_state=42,
                stratify=stratify_target,
            )

            clf = Pipeline(
                [
                    ("scaler", StandardScaler()),
                    (
                        "model",
                        RandomForestClassifier(
                            n_estimators=150,
                            random_state=42,
                            class_weight="balanced",
                        ),
                    ),
                ]
            )
            clf.fit(X_train, y_train)

            y_pred = clf.predict(X_test)
            metrics = {
                "accuracy": round(float(accuracy_score(y_test, y_pred)), 4),
                "precision": round(
                    float(precision_score(y_test, y_pred, zero_division=0)), 4
                ),
                "recall": round(
                    float(recall_score(y_test, y_pred, zero_division=0)), 4
                ),
                "f1": round(float(f1_score(y_test, y_pred, zero_division=0)), 4),
            }

            base_dir = Path(getattr(settings, "BASE_DIR", "."))
            artifacts_dir = base_dir / "ml_artifacts" / "risk_predictions"
            artifacts_dir.mkdir(parents=True, exist_ok=True)
            artifact_path = artifacts_dir / f"{name}_{version}.joblib"
            joblib.dump(clf, artifact_path)

            PredictionModelVersion.objects.filter(
                status__in=[
                    PredictionModelVersion.Status.ACTIVE,
                    PredictionModelVersion.Status.TRAINING,
                ]
            ).exclude(pk=model_version.pk).update(
                status=PredictionModelVersion.Status.INACTIVE
            )

            rel_path = str(artifact_path.relative_to(base_dir))
            model_version.status = PredictionModelVersion.Status.ACTIVE
            model_version.model_file = rel_path
            model_version.evaluation_metrics = metrics
            model_version.trained_at = timezone.now()
            model_version.save(
                update_fields=[
                    "status",
                    "model_file",
                    "evaluation_metrics",
                    "trained_at",
                ]
            )

            self.stdout.write(
                self.style.SUCCESS(
                    f"Trained {model_version} "
                    f"(records={total_records}, metrics={metrics}) -> {rel_path}"
                )
            )
        except Exception as exc:
            model_version.status = PredictionModelVersion.Status.FAILED
            model_version.save(update_fields=["status"])
            self.stdout.write(self.style.ERROR(f"Training failed: {exc}"))