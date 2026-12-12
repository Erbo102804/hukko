"""Input validation at the API boundary (same rules as the FastAPI site)."""
from __future__ import annotations

from rest_framework import serializers

from reelpilot.web import auth as rules

from .models import User


def _rule(check, value):
    try:
        return check(value)
    except ValueError as exc:
        raise serializers.ValidationError(str(exc)) from None


class SignupSerializer(serializers.Serializer):
    email = serializers.CharField(max_length=254)
    password = serializers.CharField(max_length=200, trim_whitespace=False)
    birth_date = serializers.CharField(required=False, allow_blank=True, default="")

    def validate_email(self, value: str) -> str:
        email = _rule(rules.normalize_email, value)
        if User.objects.filter(email=email).exists():
            raise serializers.ValidationError("Такой email уже зарегистрирован")
        return email

    def validate_password(self, value: str) -> str:
        return _rule(rules.check_password, value)

    def validate_birth_date(self, value: str) -> str:
        return _rule(rules.check_birth_date, value)


class LoginSerializer(serializers.Serializer):
    email = serializers.CharField(max_length=254)
    password = serializers.CharField(max_length=200, trim_whitespace=False)
    code = serializers.CharField(required=False, allow_blank=True, default="", max_length=20)


class CodeSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=20)


class DisableSerializer(serializers.Serializer):
    password = serializers.CharField(max_length=200, trim_whitespace=False)
    code = serializers.CharField(max_length=20)


class MeSerializer(serializers.ModelSerializer):
    two_factor = serializers.BooleanField(source="totp_on", read_only=True)

    class Meta:
        model = User
        fields = ["id", "email", "plan", "birth_date", "two_factor", "created_at"]
        read_only_fields = fields
