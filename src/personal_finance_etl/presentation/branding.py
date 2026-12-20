"""Shared attribution and branding metadata for presentation entry points.

Owns
----
- Canonical author display name, GitHub profile URL, and repository URL.
- Runtime version lookup helper safe for source, wheel, and frozen builds.

Does not own
-------------
- UI widget layouts or styling tokens (owned by presentation.desktop).
- Terminal formatting or Rich markup (owned by presentation.cli).
"""

from __future__ import annotations

import importlib.metadata

__all__ = [
    "AUTHOR_DISPLAY",
    "AUTHOR_URL",
    "REPO_URL",
    "get_app_version",
]

AUTHOR_DISPLAY = "shan.tk (Sudharshan TK)"
AUTHOR_URL = "https://github.com/tks18"
REPO_URL = "https://github.com/tks18/personal-finance-etl"


def get_app_version() -> str:
    """Return the installed package version, falling back gracefully."""
    try:
        return importlib.metadata.version("personal-finance-etl")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"
