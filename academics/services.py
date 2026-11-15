from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from students.models import UnitEnrollment

from .models import Assessment, AssessmentSubmission


GRADE_SCALE = [
    (Decimal("70"), "A"),
    (Decimal("60"), "B"),
    (Decimal("50"), "C"),
    (Decimal("40"), "D"),
    (Decimal("0"), "F"),
]


@transaction.atomic
def create_assessment(
    *,
    offering,
    assessment_type,
    instructions,
    due_date,
    created_by,
):
    if assessment_type not in Assessment.MAX_MARKS:
        raise ValidationError(
            "Invalid assessment type."
        )

    if Assessment.objects.filter(
        offering=offering,
        assessment_type=assessment_type,
    ).exists():
        raise ValidationError(
            "This assessment has already been created for this unit."
        )

    assessment = Assessment(
        offering=offering,
        assessment_type=assessment_type,
        instructions=instructions,
        due_date=due_date,
        created_by=created_by,
    )

    assessment.save()

    return assessment


@transaction.atomic
def publish_assessment(*, assessment):
    if assessment.is_published:
        return assessment

    assessment.is_published = True

    assessment.save(
        update_fields=[
            "is_published",
            "updated_at",
        ]
    )

    return assessment


@transaction.atomic
def submit_assessment(
    *,
    assessment,
    enrollment,
    answer_text,
    attachment=None,
):
    if not assessment.is_published:
        raise ValidationError(
            "This assessment is not available for submission."
        )

    if assessment.offering_id != enrollment.offering_id:
        raise ValidationError(
            "This student is not enrolled in the assessment unit."
        )

    if enrollment.status != UnitEnrollment.Status.ACTIVE:
        raise ValidationError(
            "Only active unit enrolments can submit assessments."
        )

    if (
        assessment.due_date
        and timezone.now() > assessment.due_date
    ):
        raise ValidationError(
            "The submission deadline has passed."
        )

    submission, created = (
        AssessmentSubmission.objects.select_for_update().get_or_create(
            assessment=assessment,
            unit_enrollment=enrollment,
        )
    )

    if submission.marked_at:
        raise ValidationError(
            "This submission has already been marked and cannot be changed."
        )

    submission.answer_text = answer_text

    if attachment:
        submission.attachment = attachment

    submission.submitted_at = timezone.now()

    submission.save()

    return submission


@transaction.atomic
def mark_submission(
    *,
    submission,
    marks,
    feedback,
    marked_by,
):
    if not submission.assessment.is_published:
        raise ValidationError(
            "Only published assessments can be marked."
        )

    if marked_by is None:
        raise ValidationError(
            "The teacher marking this submission must be identified."
        )

    if marks is None:
        raise ValidationError(
            "Enter the marks awarded."
        )

    marks = Decimal(str(marks))

    maximum = Decimal(
        str(submission.assessment.max_marks)
    )

    if marks < Decimal("0"):
        raise ValidationError(
            "Marks cannot be negative."
        )

    if marks > maximum:
        raise ValidationError(
            f"Marks must be between 0 and {maximum}."
        )

    submission.marks = marks
    submission.feedback = feedback
    submission.marked_by = marked_by
    submission.marked_at = timezone.now()

    submission.save()

    return submission


def get_grade_letter(percentage):
    percentage = Decimal(str(percentage))

    for minimum, grade in GRADE_SCALE:
        if percentage >= minimum:
            return grade

    return "F"


def calculate_unit_grade(enrollment):
    """
    Calculates a student's result using the five fixed assessments.

    Assessment maxima:
        CAT 1:             5
        CAT 2:             5
        Assignment 1:     10
        Assignment 2:     10
        Final Examination: 70

    Missing assessments and unmarked submissions contribute zero.

    A result is final only when all five assessment types have been marked.
    """

    submissions = (
        AssessmentSubmission.objects.filter(
            unit_enrollment=enrollment,
            assessment__offering=enrollment.offering,
        )
        .select_related("assessment")
    )

    submission_by_type = {
        submission.assessment.assessment_type: submission
        for submission in submissions
    }

    assessment_types = [
        Assessment.Type.CAT_1,
        Assessment.Type.CAT_2,
        Assessment.Type.ASSIGNMENT_1,
        Assessment.Type.ASSIGNMENT_2,
        Assessment.Type.EXAM,
    ]

    rows = []

    total_marks = Decimal("0.00")
    completed_count = 0

    for assessment_type in assessment_types:

        maximum = Decimal(
            str(Assessment.MAX_MARKS[assessment_type])
        )

        submission = submission_by_type.get(
            assessment_type
        )

        if submission and submission.marks is not None:
            awarded = Decimal(
                str(submission.marks)
            )

            completed_count += 1
            status = "MARKED"

        elif submission and submission.submitted_at:
            awarded = Decimal("0.00")
            status = "AWAITING MARKING"

        else:
            awarded = Decimal("0.00")
            status = "MISSING"

        total_marks += awarded

        rows.append({
            "assessment_type": assessment_type,
            "assessment_label": dict(
                Assessment.Type.choices
            )[assessment_type],
            "maximum": maximum,
            "awarded": awarded,
            "status": status,
            "submission": submission,
        })

    total_marks = total_marks.quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )

    percentage = (
        total_marks / Decimal("100")
    ) * Decimal("100")

    percentage = percentage.quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )

    return {
        "rows": rows,
        "total_marks": total_marks,
        "total_maximum": Decimal("100.00"),
        "percentage": percentage,
        "grade": get_grade_letter(percentage),
        "completed_count": completed_count,
        "assessment_count": 5,
        "is_final": completed_count == 5,
    }