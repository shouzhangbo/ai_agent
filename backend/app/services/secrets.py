import os
from typing import Any

from app.config import settings

MASK = "***"
_SENSITIVE_KEYS = {"secret", "token", "password", "webhook", "access_token"}


def resolve_secret_ref(ref: str | None) -> str:
    """Resolve a credential reference. Only env:/settings: schemes are supported."""
    if not ref or ":" not in ref:
        raise ValueError("invalid secret_ref")
    scheme, _, name = ref.partition(":")
    if scheme == "env":
        value = os.environ.get(name)
    elif scheme == "settings":
        value = getattr(settings, name, None)
    else:
        raise ValueError(f"unsupported secret_ref scheme: {scheme}")
    if not value:
        raise ValueError(f"secret not available: {ref}")
    return str(value)


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return (
        lowered in _SENSITIVE_KEYS
        or lowered.endswith("_secret")
        or lowered.endswith("_token")
        or lowered.endswith("_password")
    )


def mask_config(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: (MASK if _is_sensitive_key(str(key)) and item else mask_config(item))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [mask_config(item) for item in value]
    return value


def merge_masked_config(old: Any, new: Any) -> Any:
    """Keep previously stored secrets when the client sends back the mask."""
    if isinstance(new, dict) and isinstance(old, dict):
        merged: dict[str, Any] = {}
        for key, item in new.items():
            if item == MASK and key in old:
                merged[key] = old[key]
            else:
                merged[key] = merge_masked_config(old.get(key), item)
        return merged
    if isinstance(new, list) and isinstance(old, list) and len(new) == len(old):
        return [merge_masked_config(o, n) for o, n in zip(old, new)]
    return new
