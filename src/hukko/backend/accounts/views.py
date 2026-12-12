"""Sign-up (18+), sign-in with JWT (+ two-factor code), the current user, and 2FA settings."""
from __future__ import annotations

import shutil

from django.conf import settings
from django.contrib.auth import authenticate
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from reelpilot.web import twofa

from . import twofactor
from .errors import BadCredentials
from .models import User, log_event
from .serializers import CodeSerializer, DisableSerializer, LoginSerializer, MeSerializer, SignupSerializer


def tokens_for(user: User) -> dict:
    refresh = RefreshToken.for_user(user)
    return {"access": str(refresh.access_token), "refresh": str(refresh), "user": MeSerializer(user).data}


class SignupView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = "auth"

    def post(self, request):
        data = SignupSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        user = User.objects.create_user(v["email"], v["password"], birth_date=v["birth_date"])
        log_event(user, "signup", {})
        return Response(tokens_for(user), status=status.HTTP_201_CREATED)


class LoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = "auth"

    def post(self, request):
        data = LoginSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        user = authenticate(request, email=v["email"].strip().lower(), password=v["password"])
        if user is None:
            raise BadCredentials()
        twofactor.check_login(user, v["code"])
        return Response(tokens_for(user))


class MeView(APIView):
    def get(self, request):
        from studio.plans import usage

        return Response({**MeSerializer(request.user).data, **usage(request.user)})

    def delete(self, request):
        """Erase the account and everything stored about it (files included)."""
        user = request.user
        shutil.rmtree(settings.MEDIA_ROOT / str(user.pk), ignore_errors=True)
        user.delete()
        log_event(None, "user_deleted", {})
        return Response({"ok": True})


class TwoFactorView(APIView):
    def get(self, request):
        u = request.user
        return Response({"enabled": u.totp_on, "backup_left": len(u.backup_codes or []) if u.totp_on else 0})


class TwoFactorSetupView(APIView):
    def post(self, request):
        u = request.user
        if u.totp_on:
            return Response({"detail": "Двухфакторный вход уже включён"}, status=status.HTTP_409_CONFLICT)
        secret = twofa.new_secret()
        u.totp_secret = twofactor.box().seal(secret)
        u.save(update_fields=["totp_secret"])
        uri = twofa.otpauth_uri(secret, u.email)
        return Response({"secret": secret, "uri": uri, "qr": twofa.qr_svg(uri)})


class TwoFactorEnableView(APIView):
    throttle_scope = "auth"

    def post(self, request):
        body = CodeSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        u = request.user
        if u.totp_on:
            return Response({"detail": "Двухфакторный вход уже включён"}, status=status.HTTP_409_CONFLICT)
        secret = twofactor.box().open(u.totp_secret) if u.totp_secret else None
        step = twofa.verify(secret, body.validated_data["code"]) if secret else None
        if step is None:
            raise ValidationError({"detail": "Код не подошёл. Проверьте время на телефоне и введите новый код"})
        codes, hashes = twofa.new_backup_codes()
        u.totp_on, u.totp_last, u.backup_codes = True, step, hashes
        u.save(update_fields=["totp_on", "totp_last", "backup_codes"])
        log_event(u, "2fa_enabled")
        return Response({"enabled": True, "backup_codes": codes})


class TwoFactorDisableView(APIView):
    throttle_scope = "auth"

    def post(self, request):
        body = DisableSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        u = request.user
        if not u.totp_on:
            return Response({"enabled": False})
        if not u.check_password(body.validated_data["password"]):
            raise ValidationError({"detail": "Неверный пароль"})
        if not twofactor.code_ok(u, body.validated_data["code"]):
            raise ValidationError({"detail": "Неверный код"})
        User.objects.filter(pk=u.pk).update(totp_on=False, totp_secret=None, totp_last=0, backup_codes=[])
        log_event(u, "2fa_disabled")
        return Response({"enabled": False})
