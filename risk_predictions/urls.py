from django.urls import path

from . import views

app_name = "risk_predictions"

urlpatterns = [
    path(
        "admin/",
        views.admin_dashboard,
        name="admin_dashboard",
    ),
    path(
        "teacher/",
        views.teacher_dashboard,
        name="teacher_dashboard",
    ),
    path(
        "student/",
        views.student_dashboard,
        name="student_dashboard",
    ),
    path(
        "generate/<int:offering_id>/",
        views.generate_offering,
        name="generate_offering",
    ),
    path(
        "intervention/<int:prediction_id>/",
        views.create_intervention,
        name="create_intervention",
    ),
]