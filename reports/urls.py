from django.urls import path

from . import views

app_name = "reports"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("<slug:category>/", views.report_detail, name="detail"),
    path("<slug:category>/export/csv/", views.report_csv, name="csv"),
    path("<slug:category>/export/excel/", views.report_excel, name="excel"),
    path("<slug:category>/export/pdf/", views.report_pdf, name="pdf"),
]
