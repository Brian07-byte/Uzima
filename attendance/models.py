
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

        errors = {}

        if self.lesson_number is not None and self.lesson_number < 1:
            errors["lesson_number"] = (
                "Lesson number must be at least 1."
            )

        if self.offering_id and self.teacher_id:
            from teachers.models import TeachingAssignment

            assigned = TeachingAssignment.objects.filter(
                teacher_id=self.teacher_id,
                offering_id=self.offering_id,
            ).exists()

            if not assigned:
                errors["teacher"] = (
                    "This teacher is not assigned to the selected "
                    "course-unit offering."
                )

        if self.offering_id and self.lesson_number:
            offering = self.offering

            if self.lesson_number > offering.planned_lessons:
                errors["lesson_number"] = (
                    f"This unit has only {offering.planned_lessons} "
                    "planned lessons."
                )

            if self.status != self.Status.CANCELLED:
                existing_lessons = AttendanceSession.objects.filter(
                    offering_id=self.offering_id,
                    lesson_number=self.lesson_number,
                ).exclude(
                    status=self.Status.CANCELLED
                )

                if self.pk:
                    existing_lessons = existing_lessons.exclude(pk=self.pk)

                if existing_lessons.exists():
                    errors["lesson_number"] = (
                        "This lesson number has already been used "
                        "for this unit offering."
                    )

                active_session_count = AttendanceSession.objects.filter(
                    offering_id=self.offering_id,
                ).exclude(
                    status=self.Status.CANCELLED
                )

                if self.pk:
                    active_session_count = active_session_count.exclude(
                        pk=self.pk
                    )

                if active_session_count.count() >= offering.planned_lessons:
                    errors["lesson_number"] = (
                        "The planned number of lessons for this unit "
                        "has already been reached."
                    )

        if errors:
            raise ValidationError(errors)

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
