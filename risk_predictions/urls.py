from django.urls import path

from . import views

app_name = "risk_predictions"

urlpatterns = [
    path("", views.risk_home, name="home"),
    path("teacher/", views.teacher_dashboard, name="teacher_dashboard"),
    path("student/", views.student_dashboard, name="student_dashboard"),
    path("admin/", views.admin_dashboard, name="admin_dashboard"),
    path(
        "offering/<int:offering_id>/refresh/",
        views.refresh_offering_risk,
        name="refresh_offering_risk",
    ),
    path(
        "enrollment/<int:enrollment_id>/intervention/",
        views.log_intervention,
        name="log_intervention",
    ),
]
