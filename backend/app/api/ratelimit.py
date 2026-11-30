"""Per-client rate limit for the hot path. RATE_LIMIT_PER_MIN=0 disables it (bench, tests)."""

from __future__ import annotations

import os

from slowapi import Limiter
from slowapi.util import get_remote_address


def _per_min() -> int:
    try:
        return max(0, int(os.environ.get("RATE_LIMIT_PER_MIN", "600")))
    except ValueError:
        return 600


def gw_rate_limit() -> str:
    """Read at request time so tests and the bench can change it without a restart."""
    return f"{_per_min() or 1}/minute"


def rate_limit_off() -> bool:
    return _per_min() == 0


limiter = Limiter(key_func=get_remote_address)
