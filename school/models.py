
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q


class AcademicYear(models.Model):
    name = models.CharField(
        max_length=20,
        unique=True,
        help_text="Example: 2026 or 2026/2027"
    )

    start_date = models.DateField()
    end_date = models.DateField()

    is_current = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-start_date"]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_date__gt=models.F("start_date")),
                name="academic_year_end_after_start",
            ),
            models.UniqueConstraint(
                fields=["is_current"],
                condition=Q(is_current=True),
                name="one_current_academic_year",
            ),
        ]

    def clean(self):
        super().clean()

        if self.start_date and self.end_date:
            if self.end_date <= self.start_date:
                raise ValidationError({
                    "end_date": "The end date must be after the start date."
                })

    def __str__(self):
        return self.name


class Semester(models.Model):
    academic_year = models.ForeignKey(
        AcademicYear,
        on_delete=models.PROTECT,
        related_name="semesters"
    )

    name = models.CharField(
        max_length=30,
        help_text="Example: Semester 1"
    )

    semester_number = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)]
    )

    start_date = models.DateField()
    end_date = models.DateField()

    is_current = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["academic_year", "semester_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["academic_year", "semester_number"],
                name="unique_semester_number_per_year",
            ),
            models.CheckConstraint(
                condition=Q(end_date__gt=models.F("start_date")),
                name="semester_end_after_start",
            ),
            models.UniqueConstraint(
                fields=["is_current"],
                condition=Q(is_current=True),
                name="one_current_semester",
            ),
        ]

    def clean(self):
        super().clean()

        errors = {}

        if self.start_date and self.end_date:
            if self.end_date <= self.start_date:
                errors["end_date"] = (
                    "The end date must be after the start date."
                )

        if self.academic_year_id and self.start_date and self.end_date:
            academic_year = self.academic_year

            if self.start_date < academic_year.start_date:
                errors["start_date"] = (
                    "The semester cannot start before its academic year."
                )

            if self.end_date > academic_year.end_date:
                errors["end_date"] = (
                    "The semester cannot end after its academic year."
                )

        if self.is_current and not self.is_active:
            errors["is_current"] = (
                "An inactive semester cannot be the current semester."
            )

        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.name} - {self.academic_year.name}"


class Course(models.Model):
    code = models.CharField(
        max_length=30,
        unique=True
    )

    name = models.CharField(max_length=200)

    description = models.TextField(blank=True)

    duration_years = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1)]
    )

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.code} - {self.name}"


class CourseUnit(models.Model):
    code = models.CharField(
        max_length=30,
        unique=True
    )

    name = models.CharField(max_length=200)

    description = models.TextField(blank=True)

    credit_hours = models.PositiveSmallIntegerField(
        default=0
    )

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.code} - {self.name}"


class CourseUnitOffering(models.Model):
    course = models.ForeignKey(
        Course,
        on_delete=models.PROTECT,
        related_name="unit_offerings"
    )

    course_unit = models.ForeignKey(
        CourseUnit,
        on_delete=models.PROTECT,
        related_name="offerings"
    )

    academic_year = models.ForeignKey(
        AcademicYear,
        on_delete=models.PROTECT,
        related_name="unit_offerings"
    )

    semester = models.ForeignKey(
        Semester,
        on_delete=models.PROTECT,
        related_name="unit_offerings"
    )

    study_year = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)],
        help_text="The year of study for this course cohort."
    )

    planned_lessons = models.PositiveSmallIntegerField(
        default=12,
        validators=[MinValueValidator(1)],
        help_text=(
            "Total number of lessons planned for this unit "
            "during the semester. Attendance is calculated "
            "against this number."
        )
    )

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = [
            "course",
            "study_year",
            "semester",
            "course_unit",
        ]

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "course",
                    "course_unit",
                    "academic_year",
                    "semester",
                    "study_year",
                ],
                name="unique_course_unit_offering",
            ),
            models.CheckConstraint(
                condition=Q(planned_lessons__gte=1),
                name="offering_planned_lessons_positive",
            ),
        ]

    def clean(self):
        super().clean()

        errors = {}

        if self.semester_id and self.academic_year_id:
            if self.semester.academic_year_id != self.academic_year_id:
                errors["semester"] = (
                    "The selected semester must belong to the "
                    "selected academic year."
                )

        if self.course_id and self.study_year:
            if self.study_year > self.course.duration_years:
                errors["study_year"] = (
                    "Study year cannot exceed the course duration."
                )

        if self.planned_lessons is not None:
            if self.planned_lessons < 1:
                errors["planned_lessons"] = (
                    "A unit must have at least one planned lesson."
                )

        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return (
            f"{self.course.code} | "
            f"{self.course_unit.code} | "
            f"Year {self.study_year} | "
            f"{self.semester.name}"
        )
