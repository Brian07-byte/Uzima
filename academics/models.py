from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models


class Assessment(models.Model):
    """One of the five fixed assessments belonging to a unit offering."""

    class Type(models.TextChoices):
        CAT_1 = "CAT1", "CAT 1"
        CAT_2 = "CAT2", "CAT 2"
        ASSIGNMENT_1 = "ASSIGNMENT1", "Assignment 1"
        ASSIGNMENT_2 = "ASSIGNMENT2", "Assignment 2"
        EXAM = "EXAM", "Final Examination"

    MAX_MARKS = {
        Type.CAT_1: 5,
        Type.CAT_2: 5,
        Type.ASSIGNMENT_1: 10,
        Type.ASSIGNMENT_2: 10,
        Type.EXAM: 70,
    }

    TOTAL_MAX_MARKS = 100

    offering = models.ForeignKey(
        "school.CourseUnitOffering",
        on_delete=models.PROTECT,
        related_name="assessments",
    )

    assessment_type = models.CharField(
        max_length=20,
        choices=Type.choices,
    )

    instructions = models.TextField(blank=True)

    due_date = models.DateTimeField(
        null=True,
        blank=True,
    )

    is_published = models.BooleanField(default=False)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_assessments",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["offering", "assessment_type"]
        constraints = [
            models.UniqueConstraint(
                fields=["offering", "assessment_type"],
                name="unique_assessment_type_per_offering",
            ),
        ]

    @property
    def max_marks(self):
        return self.MAX_MARKS[self.assessment_type]

    @property
    def is_assignment(self):
        return self.assessment_type in {
            self.Type.ASSIGNMENT_1,
            self.Type.ASSIGNMENT_2,
        }

    def __str__(self):
        return (
            f"{self.get_assessment_type_display()} - "
            f"{self.offering}"
        )


class AssessmentSubmission(models.Model):
    """One student's response and awarded mark for one assessment."""

    assessment = models.ForeignKey(
        Assessment,
        on_delete=models.PROTECT,
        related_name="submissions",
    )

    unit_enrollment = models.ForeignKey(
        "students.UnitEnrollment",
        on_delete=models.PROTECT,
        related_name="assessment_submissions",
    )

    answer_text = models.TextField(blank=True)

    attachment = models.FileField(
        upload_to="academics/submissions/%Y/%m/",
        blank=True,
    )

    submitted_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    marks = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )

    feedback = models.TextField(blank=True)

    marked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="marked_assessment_submissions",
        null=True,
        blank=True,
    )

    marked_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = [
            "unit_enrollment__student__admission_number"
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["assessment", "unit_enrollment"],
                name="unique_student_assessment_submission",
            ),
        ]

    def clean(self):
        super().clean()

        errors = {}

        # The student must belong to the assessment's unit.
        if self.assessment_id and self.unit_enrollment_id:
            if (
                self.assessment.offering_id
                != self.unit_enrollment.offering_id
            ):
                errors["unit_enrollment"] = (
                    "The student must be enrolled in this assessment's unit."
                )

        # Awarded marks cannot exceed the fixed assessment maximum.
        if self.marks is not None and self.assessment_id:
            if self.marks > self.assessment.max_marks:
                errors["marks"] = (
                    f"Marks cannot exceed {self.assessment.max_marks}."
                )

        # Do not validate marked_by here.
        # It is assigned server-side by mark_submission().
        # AssessmentMarkForm does not contain marked_by, so validating
        # it here causes Django's ModelForm validation to raise a ValueError.

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return (
            f"{self.unit_enrollment.student.admission_number} - "
            f"{self.assessment.get_assessment_type_display()}"
        )