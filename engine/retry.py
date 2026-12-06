import random
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime


def parse_retry_after(header_val: str | None) -> float | None:
    """Parses numeric seconds or HTTP-date Retry-After headers into seconds."""
    if not header_val:
        return None
    val = header_val.strip()
    try:
        return max(0.0, float(val))
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(val)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        delta = (dt - datetime.now(UTC)).total_seconds()
        return max(0.0, delta)
    except (TypeError, ValueError):
        return None


def compute_backoff(attempt: int, base_seconds: float = 1.0, max_seconds: float = 60.0) -> float:
    """Bounded exponential backoff with full jitter."""
    exp = min(max_seconds, base_seconds * (2 ** max(0, attempt)))
    return round(random.uniform(exp * 0.5, exp), 3)
