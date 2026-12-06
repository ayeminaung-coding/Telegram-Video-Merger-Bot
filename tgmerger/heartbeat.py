"""Detect long offline periods so users can be warned about missed forwards."""

from __future__ import annotations


def should_warn_offline(last_seen: float | None, now: float, hours: float) -> bool:
    if last_seen is None:
        return False
    return now - last_seen > hours * 3600
