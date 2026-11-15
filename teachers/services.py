
import re
import secrets

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction

from .models import TeacherProfile

User = get_user_model()


def generate_employee_number(first_name):
    name_part = re.sub(
        r"[^A-Z0-9]",
        "",
        first_name.upper(),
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
    employee_number = f"{prefix}{next_number:03d}"

    # Avoid username collisions with any existing account.
    while User.objects.filter(username=employee_number).exists():
        next_number += 1
        employee_number = f"{prefix}{next_number:03d}"

    return employee_number


@transaction.atomic
def register_teacher(data):
    first_name = data["first_name"].strip()
    last_name = data["last_name"].strip()

    employee_number = generate_employee_number(first_name)
    temporary_password = secrets.token_urlsafe(12)

    user = User.objects.create_user(
        username=employee_number,
        email=data["email"],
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
