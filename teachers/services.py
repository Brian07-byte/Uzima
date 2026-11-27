import re

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction

from .models import TeacherProfile

User = get_user_model()


def generate_employee_number(first_name):
    name_part = re.sub(
        r"[^A-Z0-9]",
        "",
        (first_name or "").upper(),
    )

    if not name_part:
        raise ValidationError("A valid first name is required.")

    prefix = f"UZ-{name_part}-"

    existing_numbers = TeacherProfile.objects.filter(
        employee_number__startswith=prefix
    ).values_list("employee_number", flat=True)

    highest_number = 0

    for employee_number in existing_numbers:
        try:
            number = int(employee_number.rsplit("-", 1)[1])
            highest_number = max(highest_number, number)
        except (IndexError, ValueError):
            continue

    next_number = highest_number + 1
    return f"{prefix}{next_number:03d}"


def generate_teacher_username(first_name):
    base_username = re.sub(
        r"[^a-z0-9]",
        "",
        (first_name or "").strip().lower(),
    )

    if not base_username:
        raise ValidationError("A valid first name is required.")

    candidate = base_username
    counter = 2

    while User.objects.filter(username=candidate).exists():
        candidate = f"{base_username}{counter}"
        counter += 1

    return candidate


@transaction.atomic
def register_teacher(data):
    first_name = data["first_name"].strip()
    last_name = data["last_name"].strip()
    email = data["email"].strip().lower()

    employee_number = generate_employee_number(first_name)
    username = generate_teacher_username(first_name)
    temporary_password = email

    user = User.objects.create_user(
        username=username,
        email=email,
        first_name=first_name,
        last_name=last_name,
        phone_number=data.get("phone_number", ""),
        password=temporary_password,
        role=User.Role.TEACHER,
        must_change_password=True,
    )

    teacher = TeacherProfile.objects.create(
        user=user,
        employee_number=employee_number,
        qualification=data["qualification"],
        specialization=data.get("specialization", ""),
        date_joined=data["date_joined"],
    )

    return teacher, temporary_password