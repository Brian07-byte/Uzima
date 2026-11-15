from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class PredictionModelVersion(models.Model):
    """Tracks the algorithms used for academic risk predictions."""

    name = models.CharField(max_length=100)
    version = models.CharField(max_length=30)
    algorithm = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    training_records = models.PositiveIntegerField(default=0)
    evaluation_metrics = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["name", "version"],
                name="unique_prediction_model_version",
            ),
        ]

    def __str__(self):
        return f"{self.name} v{self.version}"


class RiskPrediction(models.Model):
    """Stores a student's predicted risk in one course unit."""

    class RiskLevel(models.TextChoices):
        LOW = "LOW", "Low Risk"
        MEDIUM = "MEDIUM", "Medium Risk"
        HIGH = "HIGH", "High Risk"
        INSUFFICIENT = "INSUFFICIENT", "Insufficient Data"

    class Method(models.TextChoices):
        BASELINE = "BASELINE", "Baseline Assessment"
        MACHINE_LEARNING = "ML", "Machine Learning"

    unit_enrollment = models.ForeignKey(
        "students.UnitEnrollment",
        on_delete=models.PROTECT,
        related_name="risk_predictions",
    )

    model_version = models.ForeignKey(
        PredictionModelVersion,
        on_delete=models.SET_NULL,
        related_name="predictions",
        null=True,
        blank=True,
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
        ordering = ["-generated_at"]
        indexes = [
            models.Index(
                fields=["unit_enrollment", "-generated_at"],
                name="risk_enrollment_date_idx",
            ),
            models.Index(
                fields=["risk_level", "-generated_at"],
                name="risk_level_date_idx",
            ),
        ]

    def clean(self):
        super().clean()

        if (
            self.risk_level == self.RiskLevel.INSUFFICIENT
            and self.risk_probability is not None
        ):
            raise ValidationError({
                "risk_probability": (
                    "An insufficient-data prediction cannot have "
                    "a failure probability."
                )
            })

        if (
            self.prediction_method == self.Method.MACHINE_LEARNING
            and self.risk_level != self.RiskLevel.INSUFFICIENT
            and self.risk_probability is None
        ):
            raise ValidationError({
                "risk_probability": (
                    "A machine-learning prediction requires "
                    "a failure probability."
                )
            })

    def __str__(self):
        return (
            f"{self.unit_enrollment.student.admission_number} - "
            f"{self.unit_enrollment.offering.course_unit.name} - "
            f"{self.get_risk_level_display()}"
        )


class RiskIntervention(models.Model):
    """Records academic support provided to a student."""

    class Action(models.TextChoices):
        CONTACTED = "CONTACTED", "Student Contacted"
        CONSULTATION = "CONSULTATION", "Academic Consultation"
        EXTRA_ASSIGNMENT = "EXTRA_ASSIGNMENT", "Extra Assignment"
        REFERRED = "REFERRED", "Referred for Academic Support"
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
        ordering = ["-created_at"]

    def __str__(self):
        return (
            f"{self.get_action_display()} - "
            f"{self.prediction.unit_enrollment.student.admission_number}"
        )