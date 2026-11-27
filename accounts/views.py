from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import PasswordChangeView
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils.crypto import get_random_string

from .forms import FinanceOfficerRegistrationForm, SimplePasswordChangeForm

User = get_user_model()


class RequiredPasswordChangeView(PasswordChangeView):
    form_class = SimplePasswordChangeForm
    template_name = "registration/password_change.html"
    success_url = reverse_lazy("dashboards:home")

    def form_valid(self, form):
        response = super().form_valid(form)

        self.request.user.must_change_password = False
        self.request.user.save(
            update_fields=["must_change_password"]
        )

        return response


def admin_required(user):
    return (
        user.is_authenticated
        and (
            user.is_superuser
            or user.role == User.Role.ADMIN
        )
    )


@login_required
def register_finance_officer(request):
    if not admin_required(request.user):
        messages.error(
            request,
            "You are not authorized to register Finance Officers."
        )
        return redirect("dashboards:home")

    if request.method == "POST":
        form = FinanceOfficerRegistrationForm(request.POST)

        if form.is_valid():
            temporary_password = get_random_string(
                length=12,
                allowed_chars="abcdefghjkmnpqrstuvwxyz"
                              "ABCDEFGHJKLMNPQRSTUVWXYZ"
                              "23456789@#$%&"
            )

            finance_officer = form.save(commit=False)

            finance_officer.role = User.Role.FINANCE
            finance_officer.is_active = True
            finance_officer.must_change_password = True

            finance_officer.set_password(temporary_password)
            finance_officer.save()

            request.session["finance_officer_created"] = {
                "username": finance_officer.username,
                "full_name": finance_officer.get_full_name(),
                "temporary_password": temporary_password,
            }

            return redirect("accounts:finance_officer_success")

    else:
        form = FinanceOfficerRegistrationForm()

    return render(
        request,
        "accounts/register_finance_officer.html",
        {"form": form},
    )


@login_required
def finance_officer_success(request):
    if not admin_required(request.user):
        return redirect("dashboards:home")

    registration = request.session.pop(
        "finance_officer_created",
        None,
    )

    if not registration:
        messages.warning(
            request,
            "There is no recent Finance Officer registration to display."
        )
        return redirect("accounts:register_finance_officer")

    return render(
        request,
        "accounts/finance_officer_success.html",
        {"registration": registration},
    )
