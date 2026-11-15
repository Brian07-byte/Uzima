from django.contrib.auth import views as auth_views
from django.urls import path

from .profile_views import profile
from .views import (
    RequiredPasswordChangeView,
    register_finance_officer,
    finance_officer_success,
)

app_name = "accounts"

urlpatterns = [
    path(
        "login/",
        auth_views.LoginView.as_view(
            template_name="registration/login.html"
        ),
        name="login",
    ),

    path(
        "logout/",
        auth_views.LogoutView.as_view(),
        name="logout",
    ),

    path(
        "password-change/",
        RequiredPasswordChangeView.as_view(),
        name="password_change",
    ),

    path(
        "profile/",
        profile,
        name="profile",
    ),

    path(
        "finance-officers/register/",
        register_finance_officer,
        name="register_finance_officer",
    ),

    path(
        "finance-officers/success/",
        finance_officer_success,
        name="finance_officer_success",
    ),
]