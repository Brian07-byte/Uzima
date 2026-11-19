
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from school.models import CourseUnitOffering
from students.models import Student, UnitEnrollment
from teachers.models import TeachingAssignment

from .forms import (
    AssessmentForm,
    AssessmentMarkForm,
    AssessmentSubmissionForm,
)
from .models import Assessment, AssessmentSubmission
from .services import (
    calculate_unit_grade,
    create_assessment,
    mark_submission,
    mark_submissions_bulk,
    publish_assessment,
    submit_assessment,
)


# ============================================================
# ACCESS CONTROL HELPERS
# ============================================================

def get_teacher_offering_access(request, offering_id):
    offering = get_object_or_404(
        CourseUnitOffering.objects.select_related(
            "course",
            "course_unit",
            "academic_year",
            "semester",
        ),
        pk=offering_id,
    )

    user = request.user

    if user.is_superuser or user.role == "ADMIN":
        return offering, False

    if user.role != "TEACHER":
        raise PermissionDenied(
            "You cannot access this teaching unit."
        )

    assigned = TeachingAssignment.objects.filter(
        teacher__user=user,
        teacher__is_active=True,
        offering=offering,
    ).exists()

    if not assigned:
        raise PermissionDenied(
            "You are not assigned to teach this unit."
        )

    return offering, True


def get_student_enrollment(request, enrollment_id):
    if request.user.role != "STUDENT":
        raise PermissionDenied(
            "This page is for students."
        )

    student = get_object_or_404(
        Student,
        user=request.user,
    )

    return get_object_or_404(
        UnitEnrollment.objects.select_related(
            "student__user",
            "offering__course",
            "offering__course_unit",
            "offering__academic_year",
            "offering__semester",
        ),
        pk=enrollment_id,
        student=student,
        status=UnitEnrollment.Status.ACTIVE,
    )


def assessment_type_order(assessment):
    assessment_types = list(Assessment.MAX_MARKS.keys())
    return assessment_types.index(assessment.assessment_type)


# ============================================================
# TEACHER ASSESSMENT LANDING PAGE
# ============================================================

@login_required
def teacher_unit_assessments(request, offering_id):
    offering, can_manage = get_teacher_offering_access(
        request,
        offering_id,
    )

    return render(
        request,
        "academics/teacher_unit_assessments.html",
        {
            "offering": offering,
            "can_manage": can_manage,
        },
    )


# ============================================================
# ASSESSMENT MANAGEMENT
# ============================================================

@login_required
def assessment_management(request, offering_id):
    offering, can_manage = get_teacher_offering_access(
        request,
        offering_id,
    )

    if not can_manage:
        raise PermissionDenied(
            "Only the assigned teacher can manage assessments."
        )

    assessments = list(
        Assessment.objects.filter(
            offering=offering,
        ).order_by("created_at")
    )

    assessments.sort(key=assessment_type_order)

    return render(
        request,
        "academics/teacher_assessment_management.html",
        {
            "offering": offering,
            "assessments": assessments,
            "can_manage": can_manage,
        },
    )


# ============================================================
# CREATE ASSESSMENT
# ============================================================

@login_required
def assessment_create(request, offering_id):
    offering, can_manage = get_teacher_offering_access(
        request,
        offering_id,
    )

    if not can_manage:
        raise PermissionDenied(
            "Only the assigned teacher can create assessments."
        )

    if not offering.is_active:
        messages.error(
            request,
            "This unit offering is inactive.",
        )

        return redirect(
            "academics:teacher_unit_assessments",
            offering_id=offering.pk,
        )

    form = AssessmentForm(
        request.POST or None,
        offering=offering,
    )

    if request.method == "POST" and form.is_valid():
        try:
            create_assessment(
                offering=offering,
                assessment_type=form.cleaned_data["assessment_type"],
                instructions=form.cleaned_data["instructions"],
                due_date=form.cleaned_data["due_date"],
                created_by=request.user,
            )

            messages.success(
                request,
                "Assessment saved as a draft. Publish it when it is ready.",
            )

            return redirect(
                "academics:assessment_management",
                offering_id=offering.pk,
            )

        except ValidationError as error:
            form.add_error(None, error)

    return render(
        request,
        "academics/assessment_form.html",
        {
            "form": form,
            "offering": offering,
        },
    )


# ============================================================
# PUBLISH ASSESSMENT
# ============================================================

@login_required
@require_POST
def assessment_publish(request, assessment_id):
    assessment = get_object_or_404(
        Assessment.objects.select_related("offering"),
        pk=assessment_id,
    )

    offering, can_manage = get_teacher_offering_access(
        request,
        assessment.offering_id,
    )

    if not can_manage:
        raise PermissionDenied(
            "Only the assigned teacher can publish assessments."
        )

    if not offering.is_active:
        messages.error(
            request,
            "This unit offering is inactive.",
        )
    else:
        try:
            publish_assessment(assessment=assessment)

            messages.success(
                request,
                "Assessment published. Students can now access it.",
            )

        except ValidationError as error:
            messages.error(
                request,
                " ".join(error.messages),
            )

    return redirect(
        "academics:assessment_management",
        offering_id=offering.pk,
    )


# ============================================================
# STUDENT UNIT ASSESSMENTS AND GRADES
# ============================================================

@login_required
def student_unit_assessments(request, enrollment_id):
    enrollment = get_student_enrollment(
        request,
        enrollment_id,
    )

    own_submissions = AssessmentSubmission.objects.filter(
        unit_enrollment=enrollment,
    )

    assessments = Assessment.objects.filter(
        offering=enrollment.offering,
        is_published=True,
    ).prefetch_related(
        Prefetch(
            "submissions",
            queryset=own_submissions,
            to_attr="my_submissions",
        )
    )

    assessments = list(assessments)
    assessments.sort(key=assessment_type_order)

    grade = calculate_unit_grade(enrollment)

    return render(
        request,
        "academics/student_unit_assessments.html",
        {
            "enrollment": enrollment,
            "assessments": assessments,
            "grade": grade,
            "now": timezone.now(),
        },
    )


# ============================================================
# STUDENT SUBMISSION
# ============================================================

@login_required
def student_assessment_submit(
    request,
    assessment_id,
    enrollment_id,
):
    enrollment = get_student_enrollment(
        request,
        enrollment_id,
    )

    assessment = get_object_or_404(
        Assessment.objects.select_related("offering"),
        pk=assessment_id,
        offering=enrollment.offering,
        is_published=True,
    )

    submission = AssessmentSubmission.objects.filter(
        assessment=assessment,
        unit_enrollment=enrollment,
    ).first()

    if submission and submission.marked_at:
        messages.error(
            request,
            "This assessment has already been marked. "
            "You can no longer change your submission.",
        )

        return redirect(
            "academics:student_unit_assessments",
            enrollment_id=enrollment.pk,
        )

    deadline_passed = bool(
        assessment.due_date
        and timezone.now() > assessment.due_date
    )

    if deadline_passed:
        messages.error(
            request,
            "The submission deadline has passed.",
        )

        return redirect(
            "academics:student_unit_assessments",
            enrollment_id=enrollment.pk,
        )

    form = AssessmentSubmissionForm(
        request.POST or None,
        request.FILES or None,
        instance=submission,
    )

    if request.method == "POST" and form.is_valid():
        try:
            submit_assessment(
                assessment=assessment,
                enrollment=enrollment,
                answer_text=form.cleaned_data["answer_text"],
                attachment=form.cleaned_data.get("attachment"),
            )

            messages.success(
                request,
                "Your assessment has been submitted successfully.",
            )

            return redirect(
                "academics:student_unit_assessments",
                enrollment_id=enrollment.pk,
            )

        except ValidationError as error:
            form.add_error(None, error)

    return render(
        request,
        "academics/student_assessment_submit.html",
        {
            "assessment": assessment,
            "enrollment": enrollment,
            "form": form,
            "submission": submission,
            "now": timezone.now(),
        },
    )


# ============================================================
# TEACHER VIEW AND BULK MARK SUBMISSIONS
# ============================================================

@login_required
def teacher_assessment_submissions(request, assessment_id):
    """
    Shows submitted students only.

    The teacher can:
        - Search by admission number or student name.
        - Open submitted answers in a modal.
        - Enter marks for multiple students.
        - Save all marks using one button.
    """

    assessment = get_object_or_404(
        Assessment.objects.select_related(
            "offering",
            "offering__course",
            "offering__course_unit",
        ),
        pk=assessment_id,
    )

    offering, can_manage = get_teacher_offering_access(
        request,
        assessment.offering_id,
    )

    if not can_manage:
        raise PermissionDenied(
            "Only the assigned teacher can manage submissions."
        )

    if not assessment.is_published:
        messages.error(
            request,
            "Publish the assessment before marking students.",
        )

        return redirect(
            "academics:assessment_management",
            offering_id=offering.pk,
        )

    submissions = list(
        AssessmentSubmission.objects.filter(
            assessment=assessment,
            submitted_at__isnull=False,
            unit_enrollment__offering=offering,
            unit_enrollment__status=UnitEnrollment.Status.ACTIVE,
        ).select_related(
            "unit_enrollment__student__user",
        ).order_by(
            "unit_enrollment__student__admission_number",
        )
    )

    if request.method == "POST":
        entries = []

        for submission in submissions:
            entries.append({
                "submission_id": submission.pk,
                "marks": request.POST.get(
                    f"marks_{submission.pk}",
                    "",
                ),
                "feedback": request.POST.get(
                    f"feedback_{submission.pk}",
                    "",
                ),
            })

        try:
            with transaction.atomic():
                saved_count = mark_submissions_bulk(
                    assessment=assessment,
                    entries=entries,
                    marked_by=request.user,
                )

            messages.success(
                request,
                f"Successfully saved marks for {saved_count} students.",
            )

            return redirect(
                "academics:teacher_assessment_submissions",
                assessment_id=assessment.pk,
            )

        except ValidationError as error:
            messages.error(
                request,
                " ".join(error.messages),
            )

    student_rows = [
        {
            "submission": submission,
            "enrollment": submission.unit_enrollment,
        }
        for submission in submissions
    ]

    marked_count = sum(
        1 for submission in submissions
        if submission.marked_at
    )

    return render(
        request,
        "academics/teacher_assessment_submissions.html",
        {
            "offering": offering,
            "assessment": assessment,
            "student_rows": student_rows,
            "submitted_count": len(submissions),
            "marked_count": marked_count,
            "unmarked_count": len(submissions) - marked_count,
        },
    )


# ============================================================
# LEGACY SINGLE-STUDENT MARKING
# ============================================================

@login_required
def assessment_mark(request, assessment_id, enrollment_id):
    """
    Retained for compatibility with the existing single-marking URL.
    The main marking workflow now uses bulk marking.
    """

    assessment = get_object_or_404(
        Assessment.objects.select_related("offering"),
        pk=assessment_id,
    )

    offering, can_manage = get_teacher_offering_access(
        request,
        assessment.offering_id,
    )

    if not can_manage:
        raise PermissionDenied(
            "Only the assigned teacher can mark this assessment."
        )

    enrollment = get_object_or_404(
        UnitEnrollment.objects.select_related("student__user"),
        pk=enrollment_id,
        offering=offering,
        status=UnitEnrollment.Status.ACTIVE,
    )

    if not assessment.is_published:
        messages.error(
            request,
            "Publish the assessment before marking students.",
        )

        return redirect(
            "academics:assessment_management",
            offering_id=offering.pk,
        )

    submission = get_object_or_404(
        AssessmentSubmission,
        assessment=assessment,
        unit_enrollment=enrollment,
        submitted_at__isnull=False,
    )

    form = AssessmentMarkForm(
        request.POST or None,
        instance=submission,
        assessment=assessment,
    )

    if request.method == "POST" and form.is_valid():
        try:
            mark_submission(
                submission=submission,
                marks=form.cleaned_data["marks"],
                feedback=form.cleaned_data["feedback"],
                marked_by=request.user,
            )

            messages.success(
                request,
                "Student marks saved successfully.",
            )

            return redirect(
                "academics:teacher_assessment_submissions",
                assessment_id=assessment.pk,
            )

        except ValidationError as error:
            form.add_error(
                None,
                "; ".join(str(message) for message in error.messages),
            )

    return render(
        request,
        "academics/assessment_mark_form.html",
        {
            "assessment": assessment,
            "offering": offering,
            "enrollment": enrollment,
            "submission": submission,
            "form": form,
        },
    )


# ============================================================
# TEACHER UNIT GRADEBOOK
# ============================================================

@login_required
def teacher_unit_gradebook(request, offering_id):
    offering, can_manage = get_teacher_offering_access(
        request,
        offering_id,
    )

    if not can_manage:
        raise PermissionDenied(
            "Only the assigned teacher can access the gradebook."
        )

    enrollments = UnitEnrollment.objects.filter(
        offering=offering,
        status=UnitEnrollment.Status.ACTIVE,
    ).select_related(
        "student",
        "student__user",
    ).order_by(
        "student__admission_number",
    )

    grade_rows = []

    for enrollment in enrollments:
        grade_rows.append({
            "enrollment": enrollment,
            "grade": calculate_unit_grade(enrollment),
        })

    return render(
        request,
        "academics/teacher_unit_gradebook.html",
        {
            "offering": offering,
            "grade_rows": grade_rows,
            "student_count": len(grade_rows),
        },
    )
