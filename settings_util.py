"""Small helpers for reading QSettings values, which come back as text ("true"/"false") on some platforms."""
from __future__ import annotations


def parse_bool(value, default: bool = False) -> bool:
    """True/False from a stored setting: accepts bools, '1'/'true' (any case); anything else is False."""
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true")


def setting_bool(settings, key: str, default: bool = False) -> bool:
    return parse_bool(settings.value(key, "true" if default else "false"), default)


def _number(settings, key: str, default, kind):
    try:
        return kind(settings.value(key, default))
    except (TypeError, ValueError):
        return default


def setting_int(settings, key: str, default: int) -> int:
    """A whole number from a stored setting; `default` when it is missing or not a number."""
    return _number(settings, key, default, int)


def setting_float(settings, key: str, default: float) -> float:
    return _number(settings, key, default, float)
