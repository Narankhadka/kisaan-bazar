from django.http import JsonResponse
from django.urls import path, include, re_path
from django.views.generic import TemplateView


def disabled(request):
    return JsonResponse(
        {"detail": "This feature is disabled in demo mode."},
        status=403,
    )


urlpatterns = [
    re_path(r"^admin/", disabled),
    re_path(r"^api/admin/", disabled),
    re_path(r"^api/alerts/", disabled),
    re_path(
        r"^api/auth/(register|send-otp|verify-otp|change-password)/",
        lambda request, *args: disabled(request),
    ),
    re_path(
        r"^api/orders/(?:verify-payment|\d+/initiate-payment)/",
        disabled,
    ),
    path("", include("config.urls")),
]

# React frontend routes
urlpatterns += [
    re_path(
        r"^(?!(?:api|admin|static|assets|media|media_private)(?:/|$))[^.]*$",
        TemplateView.as_view(template_name="index.html"),
    ),
]
