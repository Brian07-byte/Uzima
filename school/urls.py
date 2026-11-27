
from django.urls import path

from . import views

app_name = "school"

urlpatterns = [
    # School dashboard
    path(
        "",
        views.SchoolDashboardView.as_view(),
        name="dashboard",
    ),

    # Academic years
    path(
        "academic-years/",
        views.AcademicYearListView.as_view(),
        name="academic_year_list",
    ),
    path(
        "academic-years/add/",
        views.AcademicYearCreateView.as_view(),
        name="academic_year_create",
    ),
    path(
        "academic-years/<int:pk>/edit/",
        views.AcademicYearUpdateView.as_view(),
        name="academic_year_update",
    ),
    path(
        "academic-years/<int:pk>/delete/",
        views.AcademicYearDeleteView.as_view(),
        name="academic_year_delete",
    ),

    # Semesters
    path(
        "semesters/",
        views.SemesterListView.as_view(),
        name="semester_list",
    ),
    path(
        "semesters/add/",
        views.SemesterCreateView.as_view(),
        name="semester_create",
    ),
    path(
        "semesters/<int:pk>/edit/",
        views.SemesterUpdateView.as_view(),
        name="semester_update",
    ),
    path(
        "semesters/<int:pk>/delete/",
        views.SemesterDeleteView.as_view(),
        name="semester_delete",
    ),

    # Courses
    path(
        "courses/",
        views.CourseListView.as_view(),
        name="course_list",
    ),
    path(
        "courses/add/",
        views.CourseCreateView.as_view(),
        name="course_create",
    ),
    path(
        "courses/<int:pk>/edit/",
        views.CourseUpdateView.as_view(),
        name="course_update",
    ),
    path(
        "courses/<int:pk>/delete/",
        views.CourseDeleteView.as_view(),
        name="course_delete",
    ),

    # Course units
    path(
        "course-units/",
        views.CourseUnitListView.as_view(),
        name="course_unit_list",
    ),
    path(
        "course-units/add/",
        views.CourseUnitCreateView.as_view(),
        name="course_unit_create",
    ),
    path(
        "course-units/<int:pk>/edit/",
        views.CourseUnitUpdateView.as_view(),
        name="course_unit_update",
    ),
    path(
        "course-units/<int:pk>/delete/",
        views.CourseUnitDeleteView.as_view(),
        name="course_unit_delete",
    ),

    # Course unit offerings
    path(
        "offerings/",
        views.CourseUnitOfferingListView.as_view(),
        name="offering_list",
    ),
    path(
        "offerings/add/",
        views.OfferingCreateView.as_view(),
        name="offering_create",
    ),
    path(
        "offerings/<int:pk>/edit/",
        views.OfferingUpdateView.as_view(),
        name="offering_update",
    ),
    path(
        "offerings/<int:pk>/delete/",
        views.OfferingDeleteView.as_view(),
        name="offering_delete",
    ),
    
]
