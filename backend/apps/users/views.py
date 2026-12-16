from datetime import timedelta

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.decorators import method_decorator
from django_ratelimit.decorators import ratelimit
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.serializers import TokenObtainSerializer
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from .authentication import (
    EligibleJWTAuthentication, VerificationAuthentication, eligibility_error, verification_token,
)
from .models import User
from .otp import send_code, verify_code
from .serializers import RegisterSerializer, UserSerializer
from .token_views import _set_refresh_cookie


@method_decorator(
    ratelimit(key="ip", rate="5/15m", method="POST", block=True),
    name="dispatch",
)
class RateLimitedLoginView(TokenObtainPairView):
    """
    POST /api/auth/login/
    Rate-limited: max 5 attempts per IP per 15 minutes.
    Returns access token in body; refresh token in httpOnly cookie.
    Farmers with is_id_verified=False are blocked with 403.
    """

    serializer_class = TokenObtainSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.user
        error = eligibility_error(user)
        if error:
            data = {"error": error}
            if error == "pending_verification":
                data["message"] = (
                    "तपाईंको परिचयपत्र प्रमाणीकरण हुन बाँकी छ। "
                    "Admin ले verify गरेपछि login गर्न सक्नुहुनेछ।"
                )
            elif error == "phone_not_verified":
                data["message"] = "फोन verify गर्नुस्"
                data["verification_token"] = verification_token(user)
            return Response(data, status=status.HTTP_403_FORBIDDEN)

        refresh = RefreshToken.for_user(user)
        response_data = {"access": str(refresh.access_token)}
        if user.role != User.Role.ADMIN and not user.is_phone_verified:
            remaining = user.date_joined + timedelta(days=1) - timezone.now()
            response_data["warning"] = "phone_pending"
            response_data["hours_remaining"] = round(remaining.total_seconds() / 3600, 1)

        response = Response(response_data, status=status.HTTP_200_OK)
        _set_refresh_cookie(response, str(refresh))
        return response


@method_decorator(
    ratelimit(key="ip", rate="3/h", method="POST", block=True),
    name="dispatch",
)
class RegisterView(generics.CreateAPIView):
    """
    POST /api/auth/register/
    Rate-limited: max 3 registrations per IP per hour.
    """
    queryset = User.objects.all()
    serializer_class = RegisterSerializer
    permission_classes = (permissions.AllowAny,)


class MeView(generics.RetrieveUpdateAPIView):
    serializer_class = UserSerializer
    permission_classes = (permissions.IsAuthenticated,)

    def get_object(self):
        return self.request.user


class ChangePasswordView(APIView):
    """POST /api/auth/change-password/"""
    permission_classes = (permissions.IsAuthenticated,)

    def post(self, request):
        user = request.user
        data = request.data if isinstance(request.data, dict) else {}
        fields = ("current_password", "new_password", "confirm_password")
        errors = {key: "Password required." for key in fields if not isinstance(data.get(key), str)}
        if errors:
            return Response(errors, status=status.HTTP_400_BAD_REQUEST)
        current, new, confirm = (data[key] for key in fields)

        if not user.check_password(current):
            return Response(
                {"current_password": "पुरानो पासवर्ड गलत छ।"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if new != confirm:
            return Response(
                {"confirm_password": "नयाँ पासवर्ड र पुष्टि पासवर्ड मेल खाएन।"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            validate_password(new, user)
        except DjangoValidationError as e:
            return Response(
                {"new_password": list(e.messages)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        user.set_password(new)
        user.save(update_fields=["password"])
        return Response({"message": "पासवर्ड सफलतापूर्वक परिवर्तन भयो।"})


class PhoneVerificationView(APIView):
    authentication_classes = (EligibleJWTAuthentication, VerificationAuthentication)
    permission_classes = (permissions.IsAuthenticated,)


class SendOTPView(PhoneVerificationView):
    def post(self, request):
        if request.user.is_phone_verified:
            return Response({"message": "फोन पहिलेनै verify भइसकेको छ।"})
        send_code(request.user)
        return Response({"message": "OTP पठाइयो", "dev_mode": False})


class VerifyOTPView(PhoneVerificationView):
    @transaction.atomic
    def post(self, request):
        user = User.objects.select_for_update().get(pk=request.user.pk)
        code = request.data.get("otp") if isinstance(request.data, dict) else None
        verify_code(user, code)
        return Response({"verified": True})
