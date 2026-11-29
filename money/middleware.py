from django.conf import settings
from django.contrib.auth.models import User


class OpenAccessMiddleware:
    """With OPEN_ACCESS on, visitors act as the password-less "guest" account."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if settings.OPEN_ACCESS and not request.user.is_authenticated:
            request.user, created = User.objects.get_or_create(username="guest")
            if created:
                request.user.set_unusable_password()
                request.user.save()
        return self.get_response(request)


class PrivateMiddleware:
    """Money pages are never cached or indexed."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault("Cache-Control", "no-store")
        response["X-Robots-Tag"] = "noindex, nofollow"
        return response
