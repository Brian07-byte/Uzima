import re
import secrets

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from finance.models import FeeStructure
from finance.services import create_fee_invoice
from school.models import AcademicYear
from teachers.models import TeacherProfile, TeachingAssignment

from .models import Student, StudentEnrollment, UnitEnrollment


User = get_user_model()


def generate_admission_number(admission_date):
    year = admission_date.year
    prefix = "UZ/"
    suffix = f"/{year}"

    existing_numbers = Student.objects.filter(
        admission_number__startswith=prefix,
        admission_number__endswith=suffix,
    ).values_list("admission_number", flat=True)

    highest_number = 0

    for admission_number in existing_numbers:
        try:
            number = int(admission_number.split("/")[1])
            highest_number = max(highest_number, number)
        except (IndexError, ValueError):
            continue

    return f"UZ/{highest_number + 1:02d}/{year}"


def generate_temporary_password(first_name="", year=None):
    cleaned = re.sub(r"[^A-Za-z]", "", (first_name or "").strip())
    base_name = cleaned.capitalize() if cleaned else "Student"
    target_year = year or timezone.localdate().year
    return f"{base_name}@{target_year}"


@transaction.atomic
def register_student(data, registered_by):
    """
    Register a student and automatically create the invoice
    for the selected semester.

    Student registration, invoice creation and ledger charging
    happen in one database transaction.
    """

    academic_year = AcademicYear.objects.select_for_update().get(
        pk=data["academic_year"].pk
    )

    course = data["course"]
    semester = data["semester"]
    study_year = data["study_year"]

    if study_year > course.duration_years:
        raise ValidationError(
            "Study year cannot exceed the course duration."
        )

    if semester.academic_year_id != academic_year.pk:
        raise ValidationError(
            "The selected semester does not belong to the selected academic year."
        )

    if not semester.is_active:
        raise ValidationError(
            "The selected semester is inactive."
        )

    # Find the exact fee structure before creating the student.
    fee_structure = FeeStructure.objects.select_for_update().filter(
        course=course,
        academic_year=academic_year,
        semester=semester,
        study_year=study_year,
        is_active=True,
    ).first()

    if not fee_structure:
        raise ValidationError(
            "No active fee structure exists for the selected "
            f"course ({course}), academic year ({academic_year}), "
            f"semester ({semester}), and study year ({study_year}). "
            "Create and activate the matching fee structure before "
            "registering this student."
        )

    admission_number = generate_admission_number(
        data["admission_date"]
    )

    temporary_password = generate_temporary_password(
        first_name=data.get("first_name", ""),
        year=data["admission_date"].year,
    )

    user = User.objects.create_user(
        username=admission_number,
        email=data["email"],
        first_name=data["first_name"],
        last_name=data["last_name"],
        password=temporary_password,
        role=User.Role.STUDENT,
        must_change_password=True,
        phone_number=data.get("phone_number", ""),
    )

    student = Student.objects.create(
        user=user,
        admission_number=admission_number,
        admission_date=data["admission_date"],
        date_of_birth=data.get("date_of_birth"),
        gender=data.get("gender", ""),
        address=data.get("address", ""),
        guardian_name=data.get("guardian_name", ""),
        guardian_phone=data.get("guardian_phone", ""),
    )

    # This remains an academic-year-level enrollment.
    # Semester information belongs to the invoice.
    StudentEnrollment.objects.create(
        student=student,
        course=course,
        academic_year=academic_year,
        study_year=study_year,
    )

    # Creates the invoice and its confirmed ledger charge.
    invoice = create_fee_invoice(
        student=student,
        fee_structure=fee_structure,
        issued_by=registered_by,
    )

    return student, temporary_password, invoice


def check_unit_enrollment_permission(user, offering):
    """
    Administrators can manage eligible enrollments institution-wide.
    Teachers can manage enrollments only in their assigned units.
    """

    if not user.is_authenticated:
        raise PermissionDenied(
            "You must log in to manage unit enrollment."
        )

    if user.is_superuser or user.role == User.Role.ADMIN:
        return

    if user.role != User.Role.TEACHER:
        raise PermissionDenied(
            "You do not have permission to enroll students."
        )

    teacher = TeacherProfile.objects.filter(
        user=user,
        is_active=True,
    ).first()

    if not teacher:
        raise PermissionDenied(
            "Your active teacher profile could not be found."
        )

    assigned = TeachingAssignment.objects.filter(
        teacher=teacher,
        offering=offering,
    ).exists()

    if not assigned:
        raise PermissionDenied(
            "You are not assigned to teach this course unit."
        )


def eligible_students_for_offering(offering):
    """
    Return students who are actively enrolled in the exact course,
    academic year and study year of the selected unit offering.

    Already active or completed unit enrollments are excluded.
    Withdrawn enrollments can be reactivated.
    """

    return Student.objects.filter(
        enrollments__course=offering.course,
        enrollments__academic_year=offering.academic_year,
        enrollments__study_year=offering.study_year,
        enrollments__status=StudentEnrollment.Status.ACTIVE,
    ).exclude(
        unit_enrollments__offering=offering,
        unit_enrollments__status__in=[
            UnitEnrollment.Status.ACTIVE,
            UnitEnrollment.Status.COMPLETED,
        ],
    ).select_related(
        "user",
    ).distinct().order_by(
        "admission_number",
    )


@transaction.atomic
def enroll_students_in_offering(
    offering,
    student_ids,
    enrolled_by,
):
    check_unit_enrollment_permission(enrolled_by, offering)

    if not offering.is_active:
        raise ValidationError(
            "Students cannot be enrolled into an inactive unit offering."
        )

    try:
        selected_ids = {int(student_id) for student_id in student_ids}
    except (TypeError, ValueError):
        raise ValidationError("Invalid student selection.")

    if not selected_ids:
        raise ValidationError(
            "Select at least one student to enroll."
        )

    eligible_students = eligible_students_for_offering(
        offering
    ).filter(
        pk__in=selected_ids,
    )

    eligible_by_id = {
        student.pk: student
        for student in eligible_students
    }

    invalid_ids = selected_ids - set(eligible_by_id.keys())

    if invalid_ids:
        raise ValidationError(
            "Some selected students are not eligible for this course unit. "
            "Refresh the student list and try again."
        )

    enrolled_count = 0
    reactivated_count = 0

    for student in eligible_by_id.values():
        enrollment = UnitEnrollment.objects.filter(
            student=student,
            offering=offering,
        ).first()

        if enrollment:
            if enrollment.status == UnitEnrollment.Status.WITHDRAWN:
                enrollment.status = UnitEnrollment.Status.ACTIVE
                enrollment.enrollment_date = timezone.localdate()
                enrollment.enrolled_by = enrolled_by
                enrollment.full_clean()
                enrollment.save(
                    update_fields=[
                        "status",
                        "enrollment_date",
                        "enrolled_by",
                        "updated_at",
                    ]
                )
                reactivated_count += 1

            continue

        enrollment = UnitEnrollment(
            student=student,
            offering=offering,
            enrolled_by=enrolled_by,
        )
        enrollment.full_clean()
        enrollment.save()
        enrolled_count += 1

    return {
        "enrolled": enrolled_count,
        "reactivated": reactivated_count,
        "total": enrolled_count + reactivated_count,
    }
