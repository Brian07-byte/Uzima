from django.urls import path

from . import views


app_name = "academics"


urlpatterns = [
    # Teacher assessment landing page
    path(
        "units/<int:offering_id>/assessments/",
        views.teacher_unit_assessments,
        name="teacher_unit_assessments",
    ),

    # Assessment management
    path(
        "units/<int:offering_id>/assessments/manage/",
        views.assessment_management,
        name="assessment_management",
    ),

    path(
        "units/<int:offering_id>/assessments/create/",
        views.assessment_create,
        name="assessment_create",
    ),

    path(
        "assessments/<int:assessment_id>/publish/",
        views.assessment_publish,
        name="assessment_publish",
    ),

    # Student assessment viewing and submission
    path(
        "enrollments/<int:enrollment_id>/assessments/",
        views.student_unit_assessments,
        name="student_unit_assessments",
    ),

    path(
        "assessments/<int:assessment_id>/enrollments/"
        "<int:enrollment_id>/submit/",
        views.student_assessment_submit,
        name="student_assessment_submit",
    ),

    # Teacher submissions and bulk marking
    path(
        "assessments/<int:assessment_id>/submissions/",
        views.teacher_assessment_submissions,
        name="teacher_assessment_submissions",
    ),

    # Retained single-student marking route
    path(
        "assessments/<int:assessment_id>/enrollments/"
        "<int:enrollment_id>/mark/",
        views.assessment_mark,
        name="assessment_mark",
    ),

    # Dedicated Gradebook routes (Teacher & Student)
    path(
        "units/<int:offering_id>/gradebook/",
        views.teacher_unit_gradebook,
        name="teacher_unit_gradebook",
    ),

    path(
        "enrollments/<int:enrollment_id>/gradebook/",
        views.student_unit_gradebook,
        name="student_unit_gradebook",
    ),
]