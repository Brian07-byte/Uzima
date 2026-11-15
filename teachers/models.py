
from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


class TeacherProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="teacher_profile",
    )
    employee_number = models.CharField(max_length=30, unique=True)
    qualification = models.CharField(max_length=150)
    specialization = models.CharField(max_length=150, blank=True)
    date_joined = models.DateField()
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["employee_number"]

    def __str__(self):
        return f"{self.employee_number} - {self.user.get_full_name()}"


class TeachingAssignment(models.Model):
    teacher = models.ForeignKey(
        TeacherProfile,
        on_delete=models.PROTECT,
        related_name="teaching_assignments",
    )
    offering = models.ForeignKey(
        "school.CourseUnitOffering",
        on_delete=models.PROTECT,
        related_name="teaching_assignments",
    )
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = [
            "offering__academic_year",
            "offering__semester",
            "teacher__employee_number",
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["teacher", "offering"],
                name="unique_teacher_course_unit_offering",
            ),
        ]

    def __str__(self):
        return (
            f"{self.teacher.user.get_full_name()} - "
            f"{self.offering.course_unit.name}"
        )
