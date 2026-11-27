
from django.urls import path

from . import views

app_name = "attendance"

urlpatterns = [
    # Teacher
    path("teacher/units/", views.teacher_units, name="teacher_units"),
    path(
        "teacher/units/<int:offering_id>/",
        views.teacher_unit_detail,
        name="teacher_unit_detail",
    ),
    path(
        "teacher/units/<int:offering_id>/sessions/create/",
        views.create_session,
        name="create_session",
    ),
    path(
        "teacher/sessions/<int:session_id>/mark/",
        views.mark_attendance,
        name="mark",
    ),

    # Shared read-only session detail for teacher and admin
    path(
        "sessions/<int:session_id>/",
        views.session_detail,
        name="session_detail",
    ),

    # Student
    path("student/", views.student_attendance, name="student_attendance"),
    path(
        "student/units/<int:enrollment_id>/",
        views.student_unit_attendance,
        name="student_unit_attendance",
    ),

path("units/<int:offering_id>/desk/", views.attendance_desk, name="desk"),
path("units/<int:offering_id>/desk/<int:session_id>/", views.attendance_desk, name="desk_session"),


    # Administrator
    path("admin/", views.admin_attendance, name="admin_attendance"),
]
