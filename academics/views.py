from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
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
    publish_assessment,
    submit_assessment,
)


# ============================================================
# ACCESS CONTROL HELPERS
# ============================================================

def get_teacher_offering_access(request, offering_id):
    """
    Return the requested unit offering and whether the user
    is permitted to manage its assessments.

    Administrators:
        Can view the assessment overview only.

    Assigned teachers:
        Can manage assessments, submissions and marks.

    Other users:
        Cannot access this teacher workspace.
    """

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

    # Administrators have read-only access to the overview.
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
    """
    Retrieve an active unit enrolment belonging to the
    currently authenticated student.

    A student cannot access another student's enrolment.
    """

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


# ============================================================
# TEACHER / ADMIN UNIT ASSESSMENT OVERVIEW
# ============================================================

@login_required
def teacher_unit_assessments(request, offering_id):
    """
    Display assessments belonging to a particular unit offering.

    Assigned teachers can manage the assessments.

    Administrators can view the assessment overview but cannot
    create, publish, mark or manage assessments.
    """

    offering, can_manage = get_teacher_offering_access(
        request,
        offering_id,
    )

    assessments = Assessment.objects.filter(
        offering=offering,
    ).order_by(
        "assessment_type",
    )

    return render(
        request,
        "academics/teacher_unit_assessments.html",
        {
            "offering": offering,
            "assessments": assessments,
            "can_manage": can_manage,
            "active_student_count": offering.student_enrollments.filter(
                status=UnitEnrollment.Status.ACTIVE,
            ).count(),
            "total_assessment_count": assessments.count(),
            "total_assessment_types": len(Assessment.Type.choices),
        },
    )


# ============================================================
# CREATE ASSESSMENT
# ============================================================

@login_required
def assessment_create(request, offering_id):
    """
    Allow an assigned teacher to create an assessment
    for their unit offering.

    Maximum marks are controlled by the Assessment model.
    Teachers cannot choose or modify assessment maxima.
    """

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
                "Assessment created successfully.",
            )

            return redirect(
                "academics:teacher_unit_assessments",
                offering_id=offering.pk,
            )

        except ValidationError as error:
            form.add_error(
                None,
                error,
            )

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
    """
    Publish an assessment so enrolled students can see
    and submit their work.
    """

    assessment = get_object_or_404(
        Assessment.objects.select_related(
            "offering",
        ),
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
            publish_assessment(
                assessment=assessment,
            )

            messages.success(
                request,
                "Assessment published for students.",
            )

        except ValidationError as error:
            messages.error(
                request,
                " ".join(error.messages),
            )

    return redirect(
        "academics:teacher_unit_assessments",
        offering_id=offering.pk,
    )


# ============================================================
# STUDENT UNIT ASSESSMENTS AND GRADES
# ============================================================

@login_required
def student_unit_assessments(request, enrollment_id):
    """
    Display published assessments for one of the student's
    active unit enrolments.

    The page also displays the student's calculated unit grade.
    """

    enrollment = get_student_enrollment(
        request,
        enrollment_id,
    )

    # Retrieve only this student's submissions.
    own_submissions = AssessmentSubmission.objects.filter(
        unit_enrollment=enrollment,
    )

    # Only published assessments are visible to students.
    assessments = Assessment.objects.filter(
        offering=enrollment.offering,
        is_published=True,
    ).prefetch_related(
        Prefetch(
            "submissions",
            queryset=own_submissions,
            to_attr="my_submissions",
        )
    ).order_by(
        "assessment_type",
    )

    # Use the central grading service.
    grade = calculate_unit_grade(
        enrollment,
    )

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
    """
    Allow a student to submit or update work for a published
    assessment belonging to their own active unit enrolment.

    Students cannot change submissions after marking or
    after the assessment deadline.
    """

    enrollment = get_student_enrollment(
        request,
        enrollment_id,
    )

    assessment = get_object_or_404(
        Assessment.objects.select_related(
            "offering",
        ),
        pk=assessment_id,
        offering=enrollment.offering,
        is_published=True,
    )

    submission = AssessmentSubmission.objects.filter(
        assessment=assessment,
        unit_enrollment=enrollment,
    ).first()

    # Prevent changes after marking.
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

    # Check the submission deadline.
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
            form.add_error(
                None,
                error,
            )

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
# TEACHER VIEW SUBMISSIONS
# ============================================================

@login_required
def teacher_assessment_submissions(request, assessment_id):
    """
    Display all active students enrolled in the unit and
    their submission status for a particular assessment.

    Students who have not submitted are also included so
    teachers can record zero marks where appropriate.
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

    enrollments = UnitEnrollment.objects.filter(
        offering=offering,
        status=UnitEnrollment.Status.ACTIVE,
    ).select_related(
        "student",
        "student__user",
    ).order_by(
        "student__admission_number",
    )

    submissions = AssessmentSubmission.objects.filter(
        assessment=assessment,
        unit_enrollment__offering=offering,
    ).select_related(
        "unit_enrollment",
    )

    # Build a lookup to avoid querying submissions separately
    # for every student.
    submission_map = {
        item.unit_enrollment_id: item
        for item in submissions
    }

    student_rows = []

    for enrollment in enrollments:
        student_rows.append(
            {
                "enrollment": enrollment,
                "submission": submission_map.get(enrollment.pk),
            }
        )

    submitted_count = sum(
        1
        for row in student_rows
        if row["submission"]
        and row["submission"].submitted_at
    )

    marked_count = sum(
        1
        for row in student_rows
        if row["submission"]
        and row["submission"].marked_at
    )

    return render(
        request,
        "academics/teacher_assessment_submissions.html",
        {
            "offering": offering,
            "assessment": assessment,
            "student_rows": student_rows,
            "student_count": len(student_rows),
            "submitted_count": submitted_count,
            "not_submitted_count": len(student_rows) - submitted_count,
            "marked_count": marked_count,
        },
    )


# ============================================================
# TEACHER MARK STUDENT SUBMISSION
# ============================================================

@login_required
def assessment_mark(request, assessment_id, enrollment_id):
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
            "academics:teacher_unit_assessments",
            offering_id=offering.pk,
        )

    submission, created = AssessmentSubmission.objects.get_or_create(
        assessment=assessment,
        unit_enrollment=enrollment,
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
            # Model/service validation may return errors for fields
            # that are deliberately excluded from the form, such as
            # marked_by. Attach those errors to the form itself.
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
    """
    Display calculated grades for all active students
    enrolled in a teacher's assigned unit.

    The grade calculation is handled by the central
    academics service.
    """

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
        grade_rows.append(
            {
                "enrollment": enrollment,
                "grade": calculate_unit_grade(enrollment),
            }
        )

    return render(
        request,
        "academics/teacher_unit_gradebook.html",
        {
            "offering": offering,
            "grade_rows": grade_rows,
            "student_count": len(grade_rows),
        },
    )