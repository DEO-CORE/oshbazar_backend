"""Authentication service.

Арендаторы входят только по ИНН, без ПИН-кода. Сотрудники (контролёр,
администраторы) по-прежнему входят по ИНН/логину и ПИН-коду с блокировкой.
"""
import re

from django.db.models import Q
from django.utils import timezone

from .exceptions import AccountBlocked, AccountInactive, InvalidPIN, PINLocked
from .models import User, UserRole


def normalize_identifier(value: str) -> str:
    return re.sub(r"[^\d+]", "", value or "")


def normalize_inn(value: str) -> str:
    """ИНН без пробелов и дефисов, которые люди ставят при вводе."""
    return re.sub(r"[\s-]", "", value or "")


def find_user(identifier: str) -> User | None:
    """Вход по ИНН (14 цифр); логин оставлен для учётных записей сотрудников.

    Номер телефона идентификатором входа больше не является.
    """
    identifier = (identifier or "").strip()
    if not identifier:
        return None
    inn = normalize_inn(identifier)
    if re.fullmatch(r"\d{14}", inn):
        return User.objects.filter(inn=inn).first()
    return User.objects.filter(username=identifier).first()


def pin_required(user: User) -> bool:
    """ПИН нужен всем, кроме арендаторов."""
    return user.role != UserRole.TENANT


def authenticate_pin(identifier: str, pin: str | None) -> User:
    """Validate identifier (+ PIN for staff). Raises a domain error with a stable `code`."""
    user = find_user(identifier)

    # Constant behaviour for unknown and known identifiers.
    if user is None:
        raise InvalidPIN()

    if user.is_blocked:
        raise AccountBlocked()
    if not user.is_active:
        raise AccountInactive()
    if not pin_required(user):
        return user
    if user.is_pin_locked:
        retry_after = int((user.pin_locked_until - timezone.now()).total_seconds() + 1)
        raise PINLocked(
            detail={
                "code": "pin_locked",
                "message": "Слишком много попыток ввода ПИН-кода.",
                "retry_after": max(retry_after, 1),
            }
        )

    if not pin or not user.check_pin(pin):
        user.register_failed_pin()
        raise InvalidPIN()

    user.reset_pin_attempts()
    return user
