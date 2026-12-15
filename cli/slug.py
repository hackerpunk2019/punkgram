"""Filesystem-safe target slugs for output filenames."""

from __future__ import annotations

import re


def safe_target_slug(target: str) -> str:
    """Build a filesystem-safe slug for output filenames."""
    slug = re.sub(r"^https?://", "", (target or "").strip(), flags=re.I)
    slug = slug.lstrip("@").replace("t.me/", "")
    slug = re.sub(r"[^A-Za-z0-9._+-]+", "_", slug).strip("_")
    return slug[:80] or "target"
