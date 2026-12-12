"""Users (18+, optional two-factor sign-in) and the append-only event log."""
from __future__ import annotations

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email: str, password: str | None = None, **extra) -> "User":
        user = self.model(email=self.normalize_email(email).lower(), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email: str, password: str, **extra) -> "User":
        return self.create_user(email, password, is_staff=True, is_superuser=True, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    PLANS = [("free", "Free"), ("creator", "Creator"), ("pro", "Pro")]

    email = models.EmailField(unique=True, max_length=254)
    plan = models.CharField(max_length=20, choices=PLANS, default="free")
    birth_date = models.DateField(null=True, blank=True)        # sign-up requires 18+
    totp_secret = models.TextField(null=True, blank=True)        # encrypted (TokenBox)
    totp_on = models.BooleanField(default=False)
    totp_last = models.BigIntegerField(default=0)                # last TOTP step used, against replay
    backup_codes = models.JSONField(default=list, blank=True)    # sha256 of unused backup codes
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = UserManager()
    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"

    class Meta:
        db_table = "users"

    def __str__(self) -> str:
        return self.email


class Event(models.Model):
    """Audit trail: sign-ups, plan changes, 2FA changes, refused uploads."""

    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.CASCADE, related_name="events")
    kind = models.CharField(max_length=60)
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "events"
        indexes = [models.Index(fields=["kind", "created_at"])]


def log_event(user: User | None, kind: str, payload: dict | None = None) -> None:
    Event.objects.create(user=user, kind=kind, payload=payload or {})
