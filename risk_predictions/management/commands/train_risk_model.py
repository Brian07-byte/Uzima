from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
import joblib
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline

from academics.models import Assessment, AssessmentSubmission
from risk_predictions.models import PredictionModelVersion
from risk_predictions.services.features import (
    COURSEWORK_MAX_TOTAL,
    COURSEWORK_TYPES,
    FEATURE_KEYS,
    PASS_MARK_THRESHOLD,
    build_pre_exam_features,
    extract_flat_feature_vector,
)
from risk_predictions.services.prediction_engine import evaluate_pre_exam_risk
from students.models import UnitEnrollment


class Command(BaseCommand):
    help = (
        "Train a scikit-learn pre-exam risk classifier on historical enrollments, "
        "save it as an active PredictionModelVersion, and refresh active predictions."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--name",
            default="PreExamRiskClassifier",
            help="Model name stored on PredictionModelVersion.",
        )
        parser.add_argument(
            "--model-version",
            default=None,
            help="Version string (defaults to timestamp-based version).",
        )
        parser.add_argument(
            "--min-samples",
            type=int,
            default=10,
            help="Minimum labeled historical enrollments required to train.",
        )
        parser.add_argument(
            "--include-active-offerings",
            action="store_true",
            help="Include enrollments from active offerings if historical count is small.",
        )
        parser.add_argument(
            "--skip-refresh",
            action="store_true",
            help="Skip re-scoring active unit enrollments after activating the model.",
        )

    def _derive_historical_label(self, enrollment, features):
        """
        Derive binary risk target (1 = at-risk / likely below pass threshold, 0 = on track)
        from recorded final exam marks or combined coursework + attendance standing.
        """
        exam_sub = (
            AssessmentSubmission.objects.filter(
                unit_enrollment=enrollment,
                assessment__offering=enrollment.offering,
                assessment__assessment_type=Assessment.Type.EXAM,
                marks__isnull=False,
            )
            .select_related("assessment")
            .first()
        )

        cw_earned = Decimal(str((features.get("coursework") or {}).get("earned_marks") or 0.0))

        if exam_sub:
            exam_max = Decimal(str(exam_sub.assessment.max_marks or 70))
            exam_marks = Decimal(str(exam_sub.marks))
            scaled_exam = (
                (exam_marks / exam_max) * Decimal("70.00")
                if exam_max > 0
                else Decimal("0.00")
            )
            total_projected = cw_earned + scaled_exam
            return 1 if total_projected < PASS_MARK_THRESHOLD else 0

        att_pct = (features.get("attendance") or {}).get("attendance_rate_pct")
        att_val = Decimal(str(att_pct)) if att_pct is not None else Decimal("75.00")
        cw_pass_cutoff = COURSEWORK_MAX_TOTAL * Decimal("0.50")

        if att_val < Decimal("75.00") or cw_earned < cw_pass_cutoff:
            return 1
        return 0

    def _collect_training_dataset(self, include_active_offerings):
        qs = UnitEnrollment.objects.select_related(
            "student",
            "offering__course_unit",
            "offering__course",
            "offering__semester",
            "offering__academic_year",
        )

        if not include_active_offerings:
            qs = qs.filter(offering__is_active=False)

        features_list = []
        labels = []

        for enrollment in qs:
            has_cw = AssessmentSubmission.objects.filter(
                unit_enrollment=enrollment,
                assessment__offering=enrollment.offering,
                assessment__assessment_type__in=COURSEWORK_TYPES,
                marks__isnull=False,
            ).exists()
            has_att = enrollment.attendance_records.exclude(
                session__status="CANCELLED"
            ).exists()

            if not has_cw and not has_att:
                continue

            features = build_pre_exam_features(enrollment)
            vector = extract_flat_feature_vector(features)
            label = self._derive_historical_label(enrollment, features)

            features_list.append(vector)
            labels.append(label)

        return features_list, labels

    def _refresh_active_predictions(self):
        active_enrollments = UnitEnrollment.objects.filter(
            status=UnitEnrollment.Status.ACTIVE,
            offering__is_active=True,
        ).select_related(
            "student__user",
            "offering__course_unit",
            "offering__course",
            "offering__semester",
            "offering__academic_year",
        )

        refreshed_count = 0
        ml_scored_count = 0

        for enrollment in active_enrollments:
            pred = evaluate_pre_exam_risk(enrollment, save_snapshot=True)
            refreshed_count += 1
            if pred.prediction_method == pred.Method.ML:
                ml_scored_count += 1

        return refreshed_count, ml_scored_count

    @transaction.atomic
    def handle(self, *args, **options):
        min_samples = options["min_samples"]
        include_active = options["include_active_offerings"]
        skip_refresh = options["skip_refresh"]
        model_name = options["name"]
        now = timezone.now()
        version_str = options["model_version"] or now.strftime("v%Y%m%d.%H%M%S")

        X, y = self._collect_training_dataset(include_active_offerings=include_active)

        if len(X) < min_samples:
            raise CommandError(
                f"Found only {len(X)} eligible enrollment record(s) (minimum required: {min_samples}). "
                "Seed or record more attendance/coursework data, or pass --min-samples / --include-active-offerings."
            )

        if len(set(y)) < 2:
            raise CommandError(
                "Training labels contain only a single class (all 0 or all 1). "
                "Include both at-risk and on-track student records before training."
            )

        pipeline = Pipeline(
            steps=[
                ("imputer", SimpleImputer(strategy="median")),
                ("classifier", LogisticRegression(max_iter=1000, class_weight="balanced")),
            ]
        )

        metrics_summary = {}
        if len(X) >= 12:
            stratify_target = y if min(y.count(0), y.count(1)) >= 2 else None
            X_train, X_test, y_train, y_test = train_test_split(
                X,
                y,
                test_size=0.25,
                random_state=42,
                stratify=stratify_target,
            )
            pipeline.fit(X_train, y_train)
            y_pred = pipeline.predict(X_test)
            metrics_summary["accuracy"] = round(float(accuracy_score(y_test, y_pred)), 4)
            if len(set(y_test)) == 2 and hasattr(pipeline, "predict_proba"):
                probs = pipeline.predict_proba(X_test)[:, 1]
                metrics_summary["roc_auc"] = round(float(roc_auc_score(y_test, probs)), 4)
        else:
            pipeline.fit(X, y)
            train_preds = pipeline.predict(X)
            metrics_summary["train_accuracy"] = round(float(accuracy_score(y, train_preds)), 4)

        base_dir = Path(getattr(settings, "BASE_DIR", "."))
        media_root = Path(getattr(settings, "MEDIA_ROOT", base_dir / "media"))
        models_dir = media_root / "risk_models"
        models_dir.mkdir(parents=True, exist_ok=True)

        filename = f"{model_name.lower()}_{version_str.replace('.', '_')}.joblib"
        disk_path = models_dir / filename
        joblib.dump(pipeline, disk_path)

        try:
            relative_model_path = str(disk_path.relative_to(base_dir))
        except ValueError:
            relative_model_path = str(disk_path)

        inactive_status = next(
            (
                choice_value
                for choice_value, _ in PredictionModelVersion.Status.choices
                if choice_value != PredictionModelVersion.Status.ACTIVE
            ),
            PredictionModelVersion.Status.ACTIVE,
        )

        PredictionModelVersion.objects.filter(
            status=PredictionModelVersion.Status.ACTIVE,
        ).update(status=inactive_status)

        model_version = PredictionModelVersion.objects.create(
            name=model_name,
            version=version_str,
            algorithm="LogisticRegression (Pipeline + Median Imputer)",
            feature_names=list(FEATURE_KEYS),
            model_file=relative_model_path,
            training_records=len(X),
            evaluation_metrics=metrics_summary,
            status=PredictionModelVersion.Status.ACTIVE,
            trained_at=now,
        )

        self.stdout.write(
            self.style.SUCCESS(
                f"Trained and activated {model_version.name} {model_version.version} "
                f"on {len(X)} record(s) -> {relative_model_path} | Metrics: {metrics_summary}"
            )
        )

        if not skip_refresh:
            refreshed_count, ml_scored_count = self._refresh_active_predictions()
            self.stdout.write(
                self.style.SUCCESS(
                    f"Refreshed {refreshed_count} active enrollment prediction(s) "
                    f"({ml_scored_count} scored via ML)."
                )
            )