from django.urls import path

from . import views

app_name = "finance"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("fee-structures/", views.fee_structure_list, name="fee_structure_list"),
    path("fee-structures/new/", views.fee_structure_create, name="fee_structure_create"),
    path("fee-structures/<int:pk>/edit/", views.fee_structure_update, name="fee_structure_update"),
    path("fee-structures/sync/", views.fee_structure_bulk_sync, name="fee_structure_bulk_sync"),
    path("students/search/", views.student_search, name="student_search"),
    path("students/<int:student_id>/", views.student_account, name="student_account"),
    path("students/<int:student_id>/statement/", views.student_statement, name="student_statement"),
    path("students/<int:student_id>/statement/pdf/", views.student_statement_pdf, name="student_statement_pdf"),
    path("invoices/new/", views.invoice_create, name="invoice_create"),
    path("adjustments/new/", views.adjustment_create, name="adjustment_create"),
    path("my-statement/", views.my_statement, name="my_statement"),
    path("my-statement/pdf/", views.my_statement_pdf, name="my_statement_pdf"),
    path("invoices/<int:invoice_id>/pay/", views.student_pay_invoice, name="student_pay_invoice"),
]
