
from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from students.models import Student
from teachers.models import TeacherProfile


@login_required
def profile(request):
    user = request.user

    student_profile = None
    teacher_profile = None

    if user.role == "STUDENT":
        student_profile = Student.objects.filter(
            user=user
        ).select_related("user").first()

    elif user.role == "TEACHER":
        teacher_profile = TeacherProfile.objects.filter(
            user=user
        ).select_related("user").first()

    return render(
        request,
        "accounts/profile.html",
        {
            "profile_user": user,
            "student_profile": student_profile,
            "teacher_profile": teacher_profile,
        },
    )
