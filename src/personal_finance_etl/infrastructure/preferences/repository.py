"""Filesystem repository for user preferences and recent files.

Owns
----
- Reading and writing user preferences JSON under APPDATA or user home.
- Maintaining the LRU cache of recently opened configuration and rules files.
- Filtering nonexistent files when retrieving recent configurations.

Does not own
-------------
- Configuration model definitions (owned by config.settings).
- Presentation GUI state or event dispatch (owned by presentation.desktop).
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from typing import cast


class PreferencesManager:
    """Manages reading and writing application user preferences to disk.

    Parameters
    ----------
    prefs_path : str | None, optional
        Custom path to the preferences JSON file. If None, resolves to
        `%APPDATA%/PersonalFinanceETL/prefs.json` or `~/.PersonalFinanceETL/prefs.json`.
    """

    def __init__(self, prefs_path: str | None = None) -> None:
        if prefs_path is not None:
            self.prefs_path = prefs_path
            os.makedirs(os.path.dirname(prefs_path) or ".", exist_ok=True)
            return

        app_data = os.getenv("APPDATA")
        if not app_data:
            app_data = os.path.expanduser("~")

        prefs_dir = os.path.join(app_data, "PersonalFinanceETL")
        os.makedirs(prefs_dir, exist_ok=True)
        self.prefs_path = os.path.join(prefs_dir, "prefs.json")

    def _read_data(self) -> dict[str, object]:
        """Safely load JSON preferences from disk."""
        if not os.path.exists(self.prefs_path):
            return {}
        try:
            with open(self.prefs_path, encoding="utf-8") as f:
                content = json.load(f)
                return cast("dict[str, object]", content) if isinstance(content, dict) else {}
        except Exception:
            return {}

    def _write_data(self, data: Mapping[str, object]) -> None:
        """Safely write JSON preferences to disk."""
        try:
            with open(self.prefs_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception:
            pass

    def add_recent_config(self, filepath: str) -> None:
        """Add a configuration path to the recent list in preferences.

        Parameters
        ----------
        filepath : str
            Absolute or relative path to the configuration file.
        """
        recents = self.get_recent_configs()
        if filepath in recents:
            recents.remove(filepath)
        recents.insert(0, filepath)
        recents = recents[:10]

        data = self._read_data()
        data["recent_configs"] = recents
        self._write_data(data)

    def get_recent_configs(self) -> list[str]:
        """Return a list of recent configuration file paths that exist on disk.

        Returns
        -------
        list[str]
            List of existing file paths, sorted newest first, maximum 10 items.
        """
        data = self._read_data()
        raw = data.get("recent_configs", [])
        if not isinstance(raw, list):
            return []
        items = cast(list[object], raw)
        return [str(p) for p in items if isinstance(p, str) and os.path.exists(p)]

    def add_recent_rules(self, filepath: str) -> None:
        """Add a financial rules configuration path to the recent list.

        Parameters
        ----------
        filepath : str
            Absolute or relative path to the financial rules file.
        """
        recents = self.get_recent_rules()
        if filepath in recents:
            recents.remove(filepath)
        recents.insert(0, filepath)
        recents = recents[:10]

        data = self._read_data()
        data["recent_rules"] = recents
        self._write_data(data)

    def get_recent_rules(self) -> list[str]:
        """Return a list of recent financial rules file paths that exist on disk.

        Returns
        -------
        list[str]
            List of existing file paths, sorted newest first, maximum 10 items.
        """
        data = self._read_data()
        raw = data.get("recent_rules", [])
        if not isinstance(raw, list):
            return []
        items = cast(list[object], raw)
        return [str(p) for p in items if isinstance(p, str) and os.path.exists(p)]

    def get_ui_preferences(self) -> dict[str, object]:
        """Return the dictionary of persisted presentation UI preferences.

        Returns
        -------
        dict[str, object]
            Persisted presentation preferences dictionary.
        """
        data = self._read_data()
        raw = data.get("ui_preferences", {})
        if isinstance(raw, dict):
            typed_raw = cast("dict[str, object]", raw)
            return dict(typed_raw)
        return {}

    def save_ui_preferences(self, preferences: Mapping[str, object]) -> None:
        """Safely persist presentation UI preferences.

        Parameters
        ----------
        preferences : Mapping[str, object]
            Key-value pairs of UI preferences to merge and persist.
        """
        data = self._read_data()
        existing = data.get("ui_preferences", {})
        merged: dict[str, object] = (
            dict(cast("dict[str, object]", existing)) if isinstance(existing, dict) else {}
        )
        merged.update(preferences)
        data["ui_preferences"] = merged
        self._write_data(data)

    def add_recent_studio_executable(self, filepath: str) -> None:
        """Add a Studio executable path to the recent list and set it active."""
        recents = self.get_recent_studio_executables()
        if filepath in recents:
            recents.remove(filepath)
        recents.insert(0, filepath)
        recents = recents[:10]

        data = self._read_data()
        data["recent_studio_executables"] = recents
        data["active_studio_executable"] = filepath
        self._write_data(data)

    def get_recent_studio_executables(self) -> list[str]:
        """Return recent Studio executable paths that exist on disk."""
        data = self._read_data()
        raw = data.get("recent_studio_executables", [])
        if not isinstance(raw, list):
            return []
        items = cast(list[object], raw)
        return [str(p) for p in items if isinstance(p, str) and os.path.isfile(p)]

    def get_active_studio_executable(self) -> str | None:
        """Return the currently selected Studio executable path, if any and existing."""
        data = self._read_data()
        val = data.get("active_studio_executable")
        if isinstance(val, str) and val and os.path.isfile(val):
            return val
        return None

    def set_active_studio_executable(self, filepath: str | None) -> None:
        """Persist or clear the active custom Studio executable path."""
        data = self._read_data()
        if filepath:
            data["active_studio_executable"] = filepath
            recents = self.get_recent_studio_executables()
            if filepath in recents:
                recents.remove(filepath)
            recents.insert(0, filepath)
            data["recent_studio_executables"] = recents[:10]
        else:
            data.pop("active_studio_executable", None)
        self._write_data(data)

    def get_studio_prefer_global_cli(self) -> bool:
        """Return whether the user prefers launching Studio via global CLI."""
        data = self._read_data()
        return bool(data.get("studio_prefer_global_cli", False))

    def set_studio_prefer_global_cli(self, prefer_global: bool) -> None:
        """Persist whether to prefer launching Studio via global CLI."""
        data = self._read_data()
        data["studio_prefer_global_cli"] = bool(prefer_global)
        self._write_data(data)
