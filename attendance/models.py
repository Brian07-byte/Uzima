from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class AttendanceSession(models.Model):
    """One attendance lesson for one course-unit offering."""

    class Status(models.TextChoices):
        SCHEDULED = "SCHEDULED", "Scheduled"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"

    offering = models.ForeignKey(
        "school.CourseUnitOffering",
        on_delete=models.PROTECT,
        related_name="attendance_sessions",
    )
    teacher = models.ForeignKey(
        "teachers.TeacherProfile",
        on_delete=models.PROTECT,
        related_name="attendance_sessions",
    )
    session_date = models.DateField(default=timezone.localdate)
    lesson_number = models.PositiveIntegerField()
    topic = models.CharField(max_length=200, blank=True)
    status = models.CharField(
        max_length=15,
        choices=Status.choices,
        default=Status.SCHEDULED,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-session_date", "-lesson_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["offering", "session_date", "lesson_number"],
                name="unique_attendance_lesson_per_unit_date",
            ),
            models.CheckConstraint(
                condition=Q(lesson_number__gt=0),
                name="attendance_lesson_number_positive",
            ),
        ]

    def clean(self):
        super().clean()

        if self.offering_id and self.teacher_id:
            from teachers.models import TeachingAssignment

            assigned = TeachingAssignment.objects.filter(
                teacher_id=self.teacher_id,
                offering_id=self.offering_id,
            ).exists()

            if not assigned:
                raise ValidationError({
                    "teacher": (
                        "This teacher is not assigned to the selected "
                        "course-unit offering."
                    )
                })

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return (
            f"{self.offering} - Lesson {self.lesson_number} "
            f"({self.session_date})"
        )


class AttendanceRecord(models.Model):
    """One student's attendance status in one lesson."""

    class Status(models.TextChoices):
        PRESENT = "PRESENT", "Present"
        ABSENT = "ABSENT", "Absent"
        LATE = "LATE", "Late"
        EXCUSED = "EXCUSED", "Excused"

    session = models.ForeignKey(
        AttendanceSession,
        on_delete=models.PROTECT,
        related_name="attendance_records",
    )
    unit_enrollment = models.ForeignKey(
        "students.UnitEnrollment",
        on_delete=models.PROTECT,
        related_name="attendance_records",
    )
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PRESENT,
    )
    remarks = models.CharField(max_length=255, blank=True)
    recorded_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["unit_enrollment__student__admission_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["session", "unit_enrollment"],
                name="unique_student_attendance_per_session",
            ),
        ]

    def clean(self):
        super().clean()

        if self.session_id and self.unit_enrollment_id:
            if self.session.offering_id != self.unit_enrollment.offering_id:
                raise ValidationError({
                    "unit_enrollment": (
                        "This student is not enrolled in the course unit "
                        "associated with this attendance session."
                    )
                })

            if self.session.status == AttendanceSession.Status.CANCELLED:
                raise ValidationError(
                    "Attendance cannot be recorded for a cancelled session."
                )

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return (
            f"{self.unit_enrollment.student.admission_number} - "
            f"{self.session} - {self.get_status_display()}"
        )
