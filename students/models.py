from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone


class Student(models.Model):
    class Gender(models.TextChoices):
        MALE = "MALE", "Male"
        FEMALE = "FEMALE", "Female"
        OTHER = "OTHER", "Other"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="student_profile",
    )
    admission_number = models.CharField(max_length=20, unique=True)
    admission_date = models.DateField(default=timezone.localdate)
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(
        max_length=10,
        choices=Gender.choices,
        blank=True,
    )
    address = models.CharField(max_length=255, blank=True)
    guardian_name = models.CharField(max_length=150, blank=True)
    guardian_phone = models.CharField(max_length=20, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["admission_number"]

    def __str__(self):
        return f"{self.admission_number} - {self.user.get_full_name()}"


class StudentEnrollment(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        COMPLETED = "COMPLETED", "Completed"
        SUSPENDED = "SUSPENDED", "Suspended"
        WITHDRAWN = "WITHDRAWN", "Withdrawn"

    student = models.ForeignKey(
        Student,
        on_delete=models.PROTECT,
        related_name="enrollments",
    )
    course = models.ForeignKey(
        "school.Course",
        on_delete=models.PROTECT,
        related_name="student_enrollments",
    )
    academic_year = models.ForeignKey(
        "school.AcademicYear",
        on_delete=models.PROTECT,
        related_name="student_enrollments",
    )
    study_year = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)]
    )
    enrollment_date = models.DateField(default=timezone.localdate)
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.ACTIVE,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-enrollment_date", "student__admission_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["student", "academic_year"],
                name="unique_student_academic_year_enrollment",
            ),
            models.CheckConstraint(
                condition=Q(study_year__gte=1),
                name="student_enrollment_study_year_positive",
            ),
        ]

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.course_id and self.study_year:
            if self.study_year > self.course.duration_years:
                raise ValidationError({
                    "study_year": (
                        "Study year cannot exceed the course duration."
                    )
                })

    def __str__(self):
        return (
            f"{self.student.admission_number} - "
            f"{self.course.name} ({self.academic_year.name})"
        )


class UnitEnrollment(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        WITHDRAWN = "WITHDRAWN", "Withdrawn"
        COMPLETED = "COMPLETED", "Completed"

    student = models.ForeignKey(
        Student,
        on_delete=models.PROTECT,
        related_name="unit_enrollments",
    )
    offering = models.ForeignKey(
        "school.CourseUnitOffering",
        on_delete=models.PROTECT,
        related_name="student_enrollments",
    )
    enrollment_date = models.DateField(default=timezone.localdate)
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.ACTIVE,
    )
    enrolled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="unit_enrollments_created",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = [
            "student__admission_number",
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["student", "offering"],
                name="unique_student_course_unit_offering",
            ),
        ]

    def clean(self):
        from django.core.exceptions import ValidationError

        if not self.student_id or not self.offering_id:
            return

        offering = self.offering

        eligible_enrollment_exists = StudentEnrollment.objects.filter(
            student=self.student,
            course=offering.course,
            academic_year=offering.academic_year,
            study_year=offering.study_year,
            status=StudentEnrollment.Status.ACTIVE,
        ).exists()

        if not eligible_enrollment_exists:
            raise ValidationError({
                "student": (
                    "This student is not actively enrolled in the "
                    "course, academic year and study year for this unit."
                )
            })

    def __str__(self):
        return (
            f"{self.student.admission_number} - "
            f"{self.offering.course_unit.name}"
        )