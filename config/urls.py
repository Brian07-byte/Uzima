"""
URL configuration for config project.

Public pages:
- /       -> Login page
- /home/  -> Public Uzima homepage

The authenticated application routes remain unchanged.
"""

from django.contrib import admin
from django.urls import include, path
from django.conf import settings
from django.conf.urls.static import static
from django.views.generic import RedirectView, TemplateView


urlpatterns = [
    path("admin/", admin.site.urls),

    # Public homepage.
    path(
        "home/",
        TemplateView.as_view(
            template_name="public/home.html"
        ),
        name="public_home",
    ),

    # Authentication.
    path(
        "accounts/",
        include("accounts.urls"),
    ),

    # Main application modules.
    path(
        "dashboard/",
        include("dashboards.urls"),
    ),

    path(
        "school/",
        include("school.urls"),
    ),

    path(
        "students/",
        include("students.urls"),
    ),

    path(
        "teachers/",
        include("teachers.urls"),
    ),

    path(
        "attendance/",
        include("attendance.urls"),
    ),

    path(
        "academics/",
        include("academics.urls"),
    ),

    path(
        "finance/",
        include("finance.urls"),
    ),

    path(
        "reports/",
        include("reports.urls"),
    ),

    path(
        "risk-predictions/",
        include("risk_predictions.urls"),
    ),

    # Keep the login page as the default site entry point.
    path(
        "",
        RedirectView.as_view(
            pattern_name="accounts:login",
            permanent=False,
        ),
        name="home",
    ),
]


if settings.DEBUG:
    urlpatterns += static(
        settings.MEDIA_URL,
        document_root=settings.MEDIA_ROOT,
    )