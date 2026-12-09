from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.db import connection
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.core.errors import ApiError

from .authentication import SessionAuthentication
from .permissions import IsAdministrator
from .serializers import CurrentUserSerializer, LoginSerializer


class CsrfView(APIView):
    """Sets the CSRF cookie so the SPA can make its first unsafe request (login)."""

    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(summary="Issue CSRF cookie", responses={204: None})
    @method_decorator(ensure_csrf_cookie)
    def get(self, request):
        return Response(status=status.HTTP_204_NO_CONTENT)


class LoginView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    @extend_schema(summary="Log in (session)", request=LoginSerializer,
                   responses={200: CurrentUserSerializer})
    def post(self, request):
        # DRF only enforces CSRF for already-authenticated sessions; login must be
        # protected too, otherwise another site could log a browser in (login CSRF).
        SessionAuthentication().enforce_csrf(request)
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = authenticate(request, **serializer.validated_data)
        if user is None or not user.is_active:
            raise ApiError("Invalid username or password.", code="invalid_credentials",
                           status_code=status.HTTP_401_UNAUTHORIZED)
        login(request, user)
        return Response(CurrentUserSerializer(user).data)


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(summary="Log out", request=None, responses={204: None})
    def post(self, request):
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    """Minimal authenticated endpoint: who am I and which roles do I hold."""

    permission_classes = [IsAuthenticated]

    @extend_schema(summary="Current user", responses={200: CurrentUserSerializer})
    def get(self, request):
        return Response(CurrentUserSerializer(request.user).data)


class SystemStatusView(APIView):
    """Administrator-only diagnostics; demonstrates a role-based permission boundary."""

    permission_classes = [IsAdministrator]

    @extend_schema(
        summary="System status (Administrator)",
        responses={200: inline_serializer("SystemStatus", {
            "version": serializers.CharField(),
            "database_vendor": serializers.CharField(),
            "database_server_version": serializers.IntegerField(),
            "debug": serializers.BooleanField(),
        })},
    )
    def get(self, request):
        connection.ensure_connection()
        return Response({
            "version": settings.VERSION,
            "database_vendor": connection.vendor,
            "database_server_version": connection.pg_version,
            "debug": settings.DEBUG,
        })
