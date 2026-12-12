"""One error shape for the whole API: {"detail": "..."} (+ "need_2fa": true when a code is required)."""
from __future__ import annotations

from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.views import exception_handler


class Need2FA(APIException):
    status_code = status.HTTP_401_UNAUTHORIZED
    default_detail = "Введите код из приложения-аутентификатора"


class BadCredentials(APIException):
    """401 even on views without an authentication class (DRF would turn AuthenticationFailed into 403)."""

    status_code = status.HTTP_401_UNAUTHORIZED
    default_detail = "Неверный email или пароль"


def handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        return None
    data = response.data
    if isinstance(data, dict) and "detail" not in data:   # serializer errors → first message
        field, msgs = next(iter(data.items()))
        msg = msgs[0] if isinstance(msgs, list) and msgs else msgs
        response.data = {"detail": str(msg), "field": field}
    if isinstance(exc, Need2FA):
        response.data["need_2fa"] = True
    return response
