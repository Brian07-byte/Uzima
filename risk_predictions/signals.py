from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from academics.models import Assessment, AssessmentSubmission
from attendance.models import AttendanceRecord
from risk_predictions.services import COURSEWORK_TYPES, evaluate_pre_exam_risk


def _schedule_enrollment_risk_refresh(enrollment_id):
    if not enrollment_id:
        return

    def _run():
        from students.models import UnitEnrollment

        enrollment = (
            UnitEnrollment.objects.filter(
                pk=enrollment_id,
                status=UnitEnrollment.Status.ACTIVE,
            )
            .select_related("student__user", "offering__course_unit")
            .first()
        )
        if enrollment:
            evaluate_pre_exam_risk(enrollment, save_snapshot=True)

    transaction.on_commit(_run)


@receiver(post_save, sender=AttendanceRecord)
def refresh_risk_on_attendance_save(sender, instance, **kwargs):
    _schedule_enrollment_risk_refresh(instance.unit_enrollment_id)


@receiver(post_save, sender=AssessmentSubmission)
def refresh_risk_on_coursework_save(sender, instance, **kwargs):
    assessment = instance.assessment
    if not assessment or assessment.assessment_type not in COURSEWORK_TYPES:
        return
    _schedule_enrollment_risk_refresh(instance.unit_enrollment_id)