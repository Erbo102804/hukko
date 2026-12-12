"""Two-factor sign-in (authenticator app + one-time backup codes) on the Django user model.

TOTP maths and backup-code hashing are shared with the FastAPI site (reelpilot.web.twofa).
"""
from __future__ import annotations

from django.conf import settings
from django.db import transaction

from reelpilot.web import twofa
from reelpilot.web.tokens import TokenBox

from .errors import Need2FA
from .models import User, log_event


def box() -> TokenBox:
    return TokenBox(settings.SECRET_KEY)


def code_ok(user: User, code: str | None) -> bool:
    """True if `code` is a fresh app code or an unused backup code; spends it."""
    if not code:
        return False
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=user.pk)
        step = twofa.verify(box().open(user.totp_secret) or "", code, user.totp_last or 0)
        if step is not None:
            User.objects.filter(pk=user.pk).update(totp_last=step)
            return True
        left = twofa.use_backup_code(list(user.backup_codes or []), code)
        if left is not None:
            User.objects.filter(pk=user.pk).update(backup_codes=left)
            log_event(user, "2fa_backup_used", {"left": len(left)})
            return True
    return False


def check_login(user: User, code: str | None) -> None:
    """Raises Need2FA unless two-factor is off or the code is valid."""
    if not user.totp_on:
        return
    if not code:
        raise Need2FA()
    if not code_ok(user, code):
        raise Need2FA("Неверный код")
