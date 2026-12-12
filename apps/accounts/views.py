from datetime import timedelta

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.db import IntegrityError
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from rest_framework import generics, status, viewsets
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView

from apps.accounts.models import AuditLog, Role, User
from apps.accounts.permissions import require_admin_permission
from apps.accounts.serializers import (
    AuditLogSerializer,
    LoginSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    RegisterSerializer,
    RoleSerializer,
    UserSummarySerializer,
)
from apps.accounts.services import log_audit_event

MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15


def _set_auth_cookies(response: Response, access: str, refresh: str) -> None:
    secure = not settings.DEBUG
    response.set_cookie(
        "kd_access_token",
        access,
        httponly=True,
        secure=secure,
        samesite="Lax",
        max_age=int(settings.SIMPLE_JWT["ACCESS_TOKEN_LIFETIME"].total_seconds()),
    )
    response.set_cookie(
        "kd_refresh_token",
        refresh,
        httponly=True,
        secure=secure,
        samesite="Lax",
        max_age=int(settings.SIMPLE_JWT["REFRESH_TOKEN_LIFETIME"].total_seconds()),
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie("kd_access_token")
    response.delete_cookie("kd_refresh_token")


class RegisterView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = "register"

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            user = serializer.save()
        except IntegrityError as exc:
            err_msg = str(exc).lower()
            if "phone" in err_msg:
                return Response(
                    {"phone": ["Mobile number already registered."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            return Response(
                {"email": ["Email already registered."]},
                status=status.HTTP_400_BAD_REQUEST,
            )

        refresh = RefreshToken.for_user(user)
        access = str(refresh.access_token)
        refresh_str = str(refresh)

        response = Response(
            {
                "user": UserSummarySerializer(user).data,
                "access": access,
                "refresh": refresh_str,
            },
            status=status.HTTP_201_CREATED,
        )
        if request.data.get("set_cookies", True):
            _set_auth_cookies(response, access, refresh_str)
        return response


class LoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = "login"

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"].lower()
        password = serializer.validated_data["password"]
        set_cookies = serializer.validated_data.get("set_cookies", True)

        user = User.objects.filter(email__iexact=email).first()
        if user and user.locked_until and user.locked_until > timezone.now():
            return Response(
                {"detail": "Account temporarily locked due to too many failed attempts. Try again later."},
                status=423,
            )

        if not user or not user.check_password(password):
            if user:
                user.failed_login_attempts += 1
                update_fields = ["failed_login_attempts"]
                if user.failed_login_attempts >= MAX_FAILED_LOGINS:
                    user.locked_until = timezone.now() + timedelta(minutes=LOCKOUT_MINUTES)
                    update_fields.append("locked_until")
                user.save(update_fields=update_fields)
            return Response(
                {"detail": "Invalid email or password."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        if not user.is_active:
            return Response(
                {"detail": "This account is inactive."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if user.failed_login_attempts > 0 or user.locked_until is not None:
            user.failed_login_attempts = 0
            user.locked_until = None
            user.save(update_fields=["failed_login_attempts", "locked_until"])

        refresh = RefreshToken.for_user(user)
        access = str(refresh.access_token)
        refresh_str = str(refresh)

        log_audit_event(
            actor=user,
            action="auth.login",
            target_model="User",
            target_id=str(user.id),
            request=request,
        )

        response = Response(
            {
                "user": UserSummarySerializer(user).data,
                "access": access,
                "refresh": refresh_str,
            }
        )
        if set_cookies:
            _set_auth_cookies(response, access, refresh_str)
        return response


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        refresh_token = request.data.get("refresh") or request.COOKIES.get("kd_refresh_token")
        if refresh_token:
            try:
                token = RefreshToken(refresh_token)
                token.blacklist()
            except TokenError:
                pass
        response = Response({"detail": "Successfully logged out."}, status=status.HTTP_200_OK)
        _clear_auth_cookies(response)
        return response


class CookieAwareTokenRefreshView(TokenRefreshView):
    """Supports refresh token from either JSON body (mobile) or HttpOnly cookie (web)."""

    def post(self, request, *args, **kwargs):
        data = request.data.copy() if hasattr(request.data, "copy") else dict(request.data)
        if not data.get("refresh") and request.COOKIES.get("kd_refresh_token"):
            data["refresh"] = request.COOKIES["kd_refresh_token"]

        serializer = self.get_serializer(data=data)
        try:
            serializer.is_valid(raise_exception=True)
        except TokenError as exc:
            raise InvalidToken(exc.args[0]) from exc
        response = Response(serializer.validated_data, status=status.HTTP_200_OK)
        if request.COOKIES.get("kd_refresh_token") and "access" in serializer.validated_data:
            _set_auth_cookies(
                response,
                serializer.validated_data["access"],
                serializer.validated_data.get("refresh", data["refresh"]),
            )
        return response


class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = "password_reset"

    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user:
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            token = default_token_generator.make_token(user)
            frontend_url = getattr(settings, "FRONTEND_URL", "https://krazy-deal-user.vercel.app").rstrip("/")
            reset_url = f"{frontend_url}/forgot-password?uid={uid}&token={token}"
            html_body = (
                f"<div style='font-family:Arial,sans-serif;max-width:520px;margin:0 auto;padding:24px;border:1px solid #e2e8f0;border-radius:12px;'>"
                f"<h2 style='color:#2874f0;margin-top:0;'>KrazyDeal Password Reset</h2>"
                f"<p>Hi {user.full_name},</p>"
                f"<p>We received a request to reset your KrazyDeal account password. Click the button below to set a new password:</p>"
                f"<p style='margin:24px 0;'><a href='{reset_url}' style='background:#2874f0;color:#ffffff;padding:12px 24px;border-radius:999px;text-decoration:none;font-weight:bold;display:inline-block;'>Reset Password</a></p>"
                f"<p style='font-size:12px;color:#64748b;'>Or copy and open this link:<br/>{reset_url}</p>"
                f"<p style='font-size:12px;color:#64748b;'>If you did not request this, you can safely ignore this email.</p>"
                f"</div>"
            )
            send_mail(
                subject="KrazyDeal Password Reset",
                message=(
                    f"Hi {user.full_name},\n\n"
                    f"Click the link below to reset your KrazyDeal password:\n{reset_url}\n\n"
                    f"If you did not request this, please ignore this email."
                ),
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@krazydeal.in"),
                recipient_list=[user.email],
                html_message=html_body,
                fail_silently=True,
            )
        return Response(
            {"detail": "If an account with that email exists, a password reset link has been sent."},
            status=status.HTTP_200_OK,
        )


class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = "password_reset"

    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            uid = force_str(urlsafe_base64_decode(serializer.validated_data["uid"]))
            user = User.objects.get(pk=uid, is_active=True)
        except (TypeError, ValueError, OverflowError, User.DoesNotExist):
            return Response({"detail": "Invalid reset link."}, status=status.HTTP_400_BAD_REQUEST)

        if not default_token_generator.check_token(user, serializer.validated_data["token"]):
            return Response({"detail": "Invalid or expired reset token."}, status=status.HTTP_400_BAD_REQUEST)

        user.set_password(serializer.validated_data["new_password"])
        user.failed_login_attempts = 0
        user.locked_until = None
        user.save(update_fields=["password", "failed_login_attempts", "locked_until"])
        log_audit_event(
            actor=user,
            action="auth.password_reset",
            target_model="User",
            target_id=str(user.id),
            request=request,
        )
        return Response({"detail": "Password has been reset successfully."}, status=status.HTTP_200_OK)


class CurrentUserView(generics.RetrieveUpdateAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = UserSummarySerializer

    def get_object(self):
        return self.request.user


class RoleViewSet(viewsets.ModelViewSet):
    queryset = Role.objects.all().order_by("name")
    serializer_class = RoleSerializer
    permission_classes = [require_admin_permission("roles.manage")]

    def perform_create(self, serializer):
        role = serializer.save()
        log_audit_event(
            actor=self.request.user,
            action="role.created",
            target_model="Role",
            target_id=str(role.id),
            changes={"name": role.name, "permissions": role.permissions},
            request=self.request,
        )


class AuditLogListView(generics.ListAPIView):
    queryset = AuditLog.objects.select_related("actor").all()
    serializer_class = AuditLogSerializer
    permission_classes = [require_admin_permission("audit.view")]
    filterset_fields = ["action", "target_model"]
    search_fields = ["action", "target_model", "target_id", "actor__email"]
