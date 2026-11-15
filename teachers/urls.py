
from django.urls import path

from .views import (
    TeacherCreateView,
    TeacherDetailView,
    TeacherListView,
    TeacherRegistrationSuccessView,
    TeacherUpdateView,
    TeachingAssignmentCreateView,
    TeachingAssignmentListView,
    TeachingUnitDetailView,
    TeachingUnitListView,
)

app_name = "teachers"

urlpatterns = [
    path("", TeacherListView.as_view(), name="list"),
    path("register/", TeacherCreateView.as_view(), name="register"),
    path(
        "registration-success/",
        TeacherRegistrationSuccessView.as_view(),
        name="registration_success",
    ),
    path("<int:pk>/", TeacherDetailView.as_view(), name="detail"),
    path("<int:pk>/edit/", TeacherUpdateView.as_view(), name="update"),

    path(
        "assignments/",
        TeachingAssignmentListView.as_view(),
        name="assignments",
    ),
    path(
        "assignments/create/",
        TeachingAssignmentCreateView.as_view(),
        name="assignment_create",
    ),

    path("units/", TeachingUnitListView.as_view(), name="units"),
    path(
        "units/<int:pk>/",
        TeachingUnitDetailView.as_view(),
        name="unit_detail",
    ),
]
