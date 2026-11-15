
from django.shortcuts import redirect
from django.urls import reverse, resolve


class ForcePasswordChangeMiddleware:
    """
    Prevent authenticated users with must_change_password=True
    from accessing other pages until they change their password.
    """

    ALLOWED_URL_NAMES = {
        "login",
        "logout",
        "password_change",
    }

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user

        if user.is_authenticated and user.must_change_password:
            match = resolve(request.path_info)

            if match.url_name not in self.ALLOWED_URL_NAMES:
                return redirect("accounts:password_change")

        return self.get_response(request)
