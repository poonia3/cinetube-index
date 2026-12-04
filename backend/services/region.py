"""ISO-3166-1 alpha-2 region restriction availability logic."""

from __future__ import annotations

import json
from typing import Any


def parse_region_list(raw: Any) -> list[str] | None:
    """Parse a JSON string or list of ISO-2 country codes, preserving None when absent."""
    if raw is None:
        return None
    if isinstance(raw, list):
        return [str(code).strip().upper() for code in raw if str(code).strip()]
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(code).strip().upper() for code in parsed if str(code).strip()]
        except json.JSONDecodeError:
            return None
    return None


def is_upload_available_in_country(
    region_allowed: list[str] | None,
    region_blocked: list[str] | None,
    country_code: str | None,
) -> bool:
    """Evaluate YouTube regionRestriction availability for an ISO-2 country code.

    Rules:
    - If country_code is None, empty, or "ALL": always returns True.
    - If region_allowed is not None (whitelist present): country must be in region_allowed
      (and not in region_blocked if both are set). An empty whitelist [] blocks all countries.
    - Else if region_blocked is non-empty (blacklist present): country must not be in region_blocked.
    - Else (both None or no active restrictions): unrestricted worldwide -> True.
    """
    if not country_code:
        return True
    cc = country_code.strip().upper()
    if not cc or cc == "ALL":
        return True

    blocked_set = {c.strip().upper() for c in (region_blocked or []) if c and c.strip()}

    if region_allowed is not None:
        allowed_set = {c.strip().upper() for c in region_allowed if c and c.strip()}
        return cc in allowed_set and cc not in blocked_set

    if blocked_set:
        return cc not in blocked_set

    return True


def summarize_region_status(
    region_allowed: list[str] | None,
    region_blocked: list[str] | None,
    country_code: str | None,
) -> str:
    """Return a concise human-readable region status label for UI display."""
    cc = (country_code or "ALL").strip().upper() or "ALL"
    available = is_upload_available_in_country(region_allowed, region_blocked, cc)

    if region_allowed is None and not region_blocked:
        return "Worldwide"

    if cc != "ALL":
        if available:
            if region_allowed is not None:
                preview = ", ".join(region_allowed[:3])
                extra = f" +{len(region_allowed) - 3}" if len(region_allowed) > 3 else ""
                return f"Available in {cc} ({preview}{extra})"
            return f"Available in {cc}"
        return f"Geo-blocked in {cc}"

    if region_allowed is not None:
        if not region_allowed:
            return "Restricted (no regions)"
        preview = ", ".join(region_allowed[:4])
        extra = f" +{len(region_allowed) - 4}" if len(region_allowed) > 4 else ""
        return f"Allowed: {preview}{extra}"

    blocked = region_blocked or []
    preview = ", ".join(blocked[:4])
    extra = f" +{len(blocked) - 4}" if len(blocked) > 4 else ""
    return f"Blocked in: {preview}{extra}"
