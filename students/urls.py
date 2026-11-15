
from django.urls import path

from .views import (
    StudentDetailView,
    StudentListView,
    StudentRegistrationSuccessView,
    StudentRegistrationView,
    StudentUnitDetailView,
    StudentUnitListView,
    reset_student_password,
)

app_name = "students"

urlpatterns = [
    path("", StudentListView.as_view(), name="list"),

    path("register/", StudentRegistrationView.as_view(), name="register"),

    path(
        "registration-success/",
        StudentRegistrationSuccessView.as_view(),
        name="registration_success",
    ),

    path(
        "my-units/",
        StudentUnitListView.as_view(),
        name="my_units",
    ),

    path(
        "my-units/<int:pk>/",
        StudentUnitDetailView.as_view(),
        name="unit_detail",
    ),

    path(
        "<int:pk>/",
        StudentDetailView.as_view(),
        name="detail",
    ),

    path(
        "<int:pk>/reset-password/",
        reset_student_password,
        name="reset_password",
    ),
]
