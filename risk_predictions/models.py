
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


class PredictionModelVersion(models.Model):
    class Status(models.TextChoices):
        TRAINING = "TRAINING", "Training"
        ACTIVE = "ACTIVE", "Active"
        INACTIVE = "INACTIVE", "Inactive"
        FAILED = "FAILED", "Failed"

    name = models.CharField(max_length=100)
    version = models.CharField(max_length=30)
    algorithm = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.TRAINING,
    )
    training_records = models.PositiveIntegerField(default=0)
    passed_records = models.PositiveIntegerField(default=0)
    failed_records = models.PositiveIntegerField(default=0)
    feature_names = models.JSONField(default=list, blank=True)
    evaluation_metrics = models.JSONField(default=dict, blank=True)
    model_file = models.CharField(max_length=255, blank=True)
    trained_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["name", "version"],
                name="unique_risk_model_name_version",
            )
        ]

    @property
    def is_active(self):
        return self.status == self.Status.ACTIVE

    def __str__(self):
        return f"{self.name} {self.version}"


class RiskFeatureSnapshot(models.Model):
    """
    A point-in-time copy of attendance and coursework features.

    This model stores training inputs only. It does not represent
    a risk prediction or contain a pass/fail outcome.
    """

    unit_enrollment = models.ForeignKey(
        "students.UnitEnrollment",
        on_delete=models.PROTECT,
        related_name="risk_feature_snapshots",
    )
    captured_at = models.DateTimeField(default=timezone.now)
    schema_version = models.CharField(max_length=20, default="1")
    features = models.JSONField(default=dict)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-captured_at",)
        indexes = [
            models.Index(
                fields=["unit_enrollment", "-captured_at"],
                name="risk_snapshot_enroll_time_idx",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["unit_enrollment", "captured_at"],
                name="unique_unit_feature_snapshot_time",
            )
        ]

    def clean(self):
        super().clean()

        if not isinstance(self.features, dict):
            raise ValidationError(
                {"features": "Snapshot features must be a JSON object."}
            )

        required_sections = {"attendance", "coursework"}

        if not required_sections.issubset(self.features):
            raise ValidationError(
                {
                    "features": (
                        "A valid snapshot must contain attendance "
                        "and coursework sections."
                    )
                }
            )

        if not isinstance(self.features.get("attendance"), dict):
            raise ValidationError(
                {"features": "Attendance features must be an object."}
            )

        if not isinstance(self.features.get("coursework"), dict):
            raise ValidationError(
                {"features": "Coursework features must be an object."}
            )

    def __str__(self):
        return (
            f"Feature snapshot for enrollment "
            f"{self.unit_enrollment_id} at {self.captured_at}"
        )


class RiskPrediction(models.Model):
    class RiskLevel(models.TextChoices):
        LOW = "LOW", "Low"
        MEDIUM = "MEDIUM", "Medium"
        HIGH = "HIGH", "High"
        INSUFFICIENT = "INSUFFICIENT", "Insufficient Data"

    class Method(models.TextChoices):
        BASELINE = "BASELINE", "Baseline"
        ML = "ML", "Machine Learning"

    unit_enrollment = models.ForeignKey(
        "students.UnitEnrollment",
        on_delete=models.PROTECT,
        related_name="risk_predictions",
    )
    model_version = models.ForeignKey(
        PredictionModelVersion,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="predictions",
    )
    risk_level = models.CharField(
        max_length=15,
        choices=RiskLevel.choices,
        default=RiskLevel.INSUFFICIENT,
    )
    risk_probability = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[
            MinValueValidator(0),
            MaxValueValidator(100),
        ],
    )
    prediction_method = models.CharField(
        max_length=10,
        choices=Method.choices,
        default=Method.BASELINE,
    )
    feature_snapshot = models.JSONField(default=dict, blank=True)
    contributing_factors = models.JSONField(default=list, blank=True)
    recommendation = models.TextField(blank=True)
    generated_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-generated_at",)
        indexes = [
            models.Index(
                fields=["unit_enrollment", "-generated_at"],
                name="risk_enrollment_generated_idx",
            ),
            models.Index(
                fields=["risk_level", "-generated_at"],
                name="risk_level_generated_idx",
            ),
        ]

    def clean(self):
        super().clean()

        if self.risk_level == self.RiskLevel.INSUFFICIENT:
            if self.risk_probability is not None:
                raise ValidationError(
                    {
                        "risk_probability": (
                            "An insufficient-data prediction cannot "
                            "have a risk probability."
                        )
                    }
                )

        elif (
            self.prediction_method == self.Method.ML
            and self.risk_probability is None
        ):
            raise ValidationError(
                {
                    "risk_probability": (
                        "An ML prediction must have a risk probability."
                    )
                }
            )

    def __str__(self):
        return (
            f"{self.unit_enrollment} - "
            f"{self.get_risk_level_display()}"
        )


class RiskIntervention(models.Model):
    class Action(models.TextChoices):
        CONTACTED = "CONTACTED", "Student Contacted"
        CONSULTATION = "CONSULTATION", "Academic Consultation"
        EXTRA_ASSIGNMENT = "EXTRA_ASSIGNMENT", "Extra Assignment"
        REFERRED = "REFERRED", "Referred"
        FOLLOW_UP = "FOLLOW_UP", "Follow-up"
        OTHER = "OTHER", "Other"

    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        IN_PROGRESS = "IN_PROGRESS", "In Progress"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"

    prediction = models.ForeignKey(
        RiskPrediction,
        on_delete=models.PROTECT,
        related_name="interventions",
    )
    action = models.CharField(max_length=25, choices=Action.choices)
    notes = models.TextField(blank=True)
    follow_up_date = models.DateField(null=True, blank=True)
    status = models.CharField(
        max_length=15,
        choices=Status.choices,
        default=Status.OPEN,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="risk_interventions_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [
            models.Index(
                fields=["status", "-created_at"],
                name="risk_intervention_status_idx",
            )
        ]

    def __str__(self):
        return (
            f"{self.get_action_display()} - "
            f"{self.prediction.unit_enrollment}"
        )
