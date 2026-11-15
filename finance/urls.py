from django.urls import path

from . import views

app_name = "finance"

urlpatterns = [
    # Finance staff
    path("", views.dashboard, name="dashboard"),
    path("students/search/", views.student_search, name="student_search"),
    path("students/<int:student_id>/", views.student_account, name="student_account"),
    path(
        "students/<int:student_id>/statement/",
        views.student_statement,
        name="student_statement",
    ),

    # Finance administration
    path("fee-structures/create/", views.fee_structure_create, name="fee_structure_create"),
    path("invoices/create/", views.invoice_create, name="invoice_create"),
    path("adjustments/create/", views.adjustment_create, name="adjustment_create"),

    # Student portal
    path("my-statement/", views.my_statement, name="my_statement"),
    path(
        "my-statement/pay/<int:invoice_id>/",
        views.student_pay_invoice,
        name="student_pay_invoice",
    ),
    path(
    "students/<int:student_id>/statement/pdf/",
    views.student_statement_pdf,
    name="student_statement_pdf",
),
path(
    "my-statement/pdf/",
    views.my_statement_pdf,
    name="my_statement_pdf",
),
]