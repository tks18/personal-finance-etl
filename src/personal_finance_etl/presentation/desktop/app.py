"""Unified Desktop GUI application for personal-finance-etl.

Owns
----
- DesktopApp: Root CustomTkinter window hosting the sleek top navigation bar,
  AppState synchronization coordinator, and tab view switcher.
- main: Desktop GUI launcher entry point.

Does not own
-------------
- Pipeline orchestration and execution (owned by application.pipeline).
- Database backup snapshot / restore implementation (owned by infrastructure.recovery.backup).
- Base tab layout and log box rendering (owned by presentation.desktop.base_tab).
"""

from __future__ import annotations

import os
import webbrowser
from tkinter import messagebox

# Exception TYP-003 [THIRD_PARTY_TYPING_GAP]: customtkinter lacks py.typed marker and complete stubs
import customtkinter as ctk  # type: ignore[import-untyped]
from PIL import Image

from personal_finance_etl.application.studio import validate_readable_profile_file
from personal_finance_etl.bootstrap.container import ServiceContainer
from personal_finance_etl.contracts.observability import ObservabilityEvent
from personal_finance_etl.infrastructure.filesystem.paths import resource_path
from personal_finance_etl.presentation.branding import (
    AUTHOR_DISPLAY,
    AUTHOR_URL,
    get_app_version,
)
from personal_finance_etl.presentation.desktop.configuration_tab import ConfigurationTab
from personal_finance_etl.presentation.desktop.financial_rules_tab import FinancialRulesTab
from personal_finance_etl.presentation.desktop.logs_tab import LogsTab
from personal_finance_etl.presentation.desktop.run_tab import RunTab
from personal_finance_etl.presentation.desktop.settings_tab import SettingsTab
from personal_finance_etl.presentation.desktop.state import AppState, OperationState
from personal_finance_etl.presentation.desktop.system_tab import SystemTab
from personal_finance_etl.presentation.desktop.theme import Color

__all__ = [
    "ConfigurationTab",
    "DesktopApp",
    "FinancialRulesTab",
    "LogsTab",
    "RunTab",
    "SettingsTab",
    "SystemTab",
    "main",
]

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")


# Exception TYP-003 [THIRD_PARTY_TYPING_GAP]: Subclassing untyped third-party ctk.CTk base class
class DesktopApp(ctk.CTk):  # type: ignore[misc]
    """Root application window with unified header and synchronized tab navigation."""

    def __init__(
        self,
        *,
        initial_config_path: str | None = None,
        initial_rules_path: str | None = None,
    ) -> None:
        explicit_cfg: str | None = None
        explicit_rules: str | None = None
        if initial_config_path is not None or initial_rules_path is not None:
            if not initial_config_path or not initial_rules_path:
                raise ValueError(
                    "DesktopApp requires both initial_config_path and initial_rules_path "
                    "when either is provided."
                )
            for raw_path, label in (
                (initial_config_path, "Settings"),
                (initial_rules_path, "FinancialRules"),
            ):
                err = validate_readable_profile_file(raw_path, label)
                if err is not None:
                    raise ValueError(err)
            explicit_cfg = os.path.abspath(initial_config_path)
            explicit_rules = os.path.abspath(initial_rules_path)

        super().__init__()
        self.title("Personal Finance ETL")
        self.minsize(840, 580)
        self.configure(fg_color=Color.BG)

        icon_path = resource_path("presentation/assets/logo.ico")
        if os.path.exists(icon_path):
            self.after(200, lambda: self.iconbitmap(icon_path))

        self.engine = ServiceContainer().create_engine()
        if explicit_cfg is not None and explicit_rules is not None:
            self.app_state = AppState(
                self.engine,
                initial_config_path=explicit_cfg,
                initial_rules_path=explicit_rules,
            )
            self.engine.add_recent_config(explicit_cfg)
            self.engine.add_recent_rules(explicit_rules)
        else:
            self.app_state = AppState(self.engine)

        # Restore window geometry preference safely
        ui_prefs = self.engine.get_ui_preferences()
        saved_geom = ui_prefs.get("window_geometry")
        if isinstance(saved_geom, str) and "x" in saved_geom:
            try:
                self.geometry(saved_geom)
            except Exception:
                self.geometry("1020x740")
        else:
            self.geometry("1020x740")

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=0)  # Top Navigation Header
        self.grid_rowconfigure(1, weight=1)  # Tab Content Area
        self.grid_rowconfigure(2, weight=0)  # Subtle Attribution Footer

        self.tab_buttons: dict[str, ctk.CTkButton] = {}
        self.active_tab_id: str = "run"

        self._build_top_header()
        self._build_content_views()
        self._build_footer()
        self._setup_shortcuts()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self.app_state.subscribe_config(self._on_studio_profile_changed)
        self.app_state.subscribe_rules(self._on_studio_profile_changed)

        # Restore presentation preferences
        self._restore_presentation_preferences(ui_prefs)

    def _build_top_header(self) -> None:
        """Construct the full-width app header containing branding, tab navigation, and status."""
        header = ctk.CTkFrame(self, fg_color="#0A0E17", height=54, corner_radius=0)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(0, weight=0)  # Brand
        header.grid_columnconfigure(1, weight=1)  # Tab navigation (centered)
        header.grid_columnconfigure(2, weight=0)  # Status badge

        # ── 1. Brand Block (Left) ────────────────────────────────
        brand_frame = ctk.CTkFrame(header, fg_color="transparent")
        brand_frame.grid(row=0, column=0, padx=(16, 24), pady=10, sticky="w")

        logo_path = resource_path("presentation/assets/logo.png")
        if os.path.exists(logo_path) and not os.environ.get("PYTEST_CURRENT_TEST"):
            img = ctk.CTkImage(dark_image=Image.open(logo_path), size=(28, 28))
            ctk.CTkLabel(brand_frame, image=img, text="").pack(side="left", padx=(0, 10))

        title_col = ctk.CTkFrame(brand_frame, fg_color="transparent")
        title_col.pack(side="left")

        ctk.CTkLabel(
            title_col,
            text="Personal Finance ETL",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color=Color.TEXT,
        ).pack(side="left")

        ctk.CTkLabel(
            title_col,
            text="Lakehouse",
            font=ctk.CTkFont(family="Segoe UI", size=9, weight="bold"),
            text_color="#38BDF8",
            fg_color="#0B263B",
            corner_radius=4,
        ).pack(side="left", padx=(8, 0), ipady=1, ipadx=5)

        # ── 2. Tab Navigation Switcher (Center) ──────────────────
        nav_frame = ctk.CTkFrame(
            header, fg_color="#101624", corner_radius=7, border_width=1, border_color="#1E293B"
        )
        nav_frame.grid(row=0, column=1, pady=10)

        tabs_spec = [
            ("run", "▶  Pipeline Run"),
            ("config", "⚙️  Configuration"),
            ("logs", "📋  Forensic Logs"),
            ("system", "🩺  System & Health"),
        ]

        for tab_id, tab_label in tabs_spec:
            btn = ctk.CTkButton(
                nav_frame,
                text=tab_label,
                width=135,
                height=30,
                font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
                fg_color=Color.ACCENT if tab_id == "run" else "transparent",
                hover_color=Color.ACC_HOV if tab_id == "run" else "#1E293B",
                text_color="#FFFFFF" if tab_id == "run" else "#94A3B8",
                corner_radius=5,
                command=lambda tid=tab_id: self.switch_tab(tid),
            )
            btn.pack(side="left", padx=2, pady=2)
            self.tab_buttons[tab_id] = btn

        # ── 3. Status Badge (Right) ──────────────────────────────
        status_frame = ctk.CTkFrame(header, fg_color="transparent")
        status_frame.grid(row=0, column=2, padx=(0, 16), pady=10, sticky="e")

        self.status_badge = ctk.CTkLabel(
            status_frame,
            text="● Ready",
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color="#4ADE80",
            fg_color="#062817",
            corner_radius=4,
        )
        self.status_badge.pack(side="right", ipady=2, ipadx=8)
        self.app_state.subscribe_operation(self._on_operation_changed)

        # ── 4. Bottom Divider ────────────────────────────────────
        divider = ctk.CTkFrame(self, fg_color="#1E293B", height=1, corner_radius=0)
        divider.grid(row=0, column=0, sticky="sew")

    def _build_content_views(self) -> None:
        """Instantiate initial RunTab and initialize lazy container references."""
        self.content_container = ctk.CTkFrame(self, fg_color=Color.BG, corner_radius=0)
        self.content_container.grid(row=1, column=0, sticky="nsew")
        self.content_container.grid_columnconfigure(0, weight=1)
        self.content_container.grid_rowconfigure(0, weight=1)

        self.run_tab = RunTab(
            self.content_container,
            engine=self.engine,
            app_state=self.app_state,
            on_show_studio_logs=self.show_studio_logs,
        )
        self._config_tab: ConfigurationTab | None = None
        self._logs_tab: LogsTab | None = None
        self._system_tab: SystemTab | None = None

        # Stream pipeline execution narratives to logs tab if instantiated
        self.run_tab.on_batch_status_listener = self._on_pipeline_status_batch
        self.run_tab.on_status_listener = self._on_pipeline_status

        # Display initial tab
        self.run_tab.grid(row=0, column=0, sticky="nsew")

    def _build_footer(self) -> None:
        """Construct a slim persistent footer with version and clickable author attribution."""
        footer = ctk.CTkFrame(self, fg_color="#0A0E17", height=24, corner_radius=0)
        footer.grid(row=2, column=0, sticky="ew")
        footer.grid_propagate(False)
        footer.grid_columnconfigure(0, weight=1)
        footer.grid_columnconfigure(1, weight=0)

        top_divider = ctk.CTkFrame(footer, fg_color="#1E293B", height=1, corner_radius=0)
        top_divider.place(relx=0, rely=0, relwidth=1)

        version_str = get_app_version()
        ctk.CTkLabel(
            footer,
            text=f"v{version_str}",
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color="#64748B",
        ).grid(row=0, column=0, padx=(16, 8), pady=(3, 2), sticky="w")

        author_frame = ctk.CTkFrame(footer, fg_color="transparent")
        author_frame.grid(row=0, column=1, padx=(8, 16), pady=(3, 2), sticky="e")

        ctk.CTkLabel(
            author_frame,
            text="Built by ",
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color="#475569",
        ).pack(side="left")

        author_link = ctk.CTkLabel(
            author_frame,
            text=AUTHOR_DISPLAY,
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color="#64748B",
            cursor="hand2",
        )
        author_link.pack(side="left")
        author_link.bind("<Button-1>", lambda _event: webbrowser.open(AUTHOR_URL))
        author_link.bind("<Enter>", lambda _event: author_link.configure(text_color="#38BDF8"))
        author_link.bind("<Leave>", lambda _event: author_link.configure(text_color="#64748B"))

    def _on_pipeline_status_batch(self, events: list[ObservabilityEvent]) -> None:
        """Forward real-time status batch to logs tab if instantiated."""
        if self._logs_tab is not None:
            self._logs_tab.append_narrative_batch(events)

    def _on_pipeline_status(self, event: ObservabilityEvent) -> None:
        """Forward real-time status events to logs tab if instantiated."""
        if self._logs_tab is not None:
            self._logs_tab.append_narrative_event(event)

    @property
    def config_tab(self) -> ConfigurationTab:
        """Lazily instantiate ConfigurationTab on first access."""
        if self._config_tab is None:
            self._config_tab = ConfigurationTab(
                self.content_container,
                engine=self.engine,
                app_state=self.app_state,
            )
        return self._config_tab

    @property
    def logs_tab(self) -> LogsTab:
        """Lazily instantiate LogsTab on first access."""
        if self._logs_tab is None:
            self._logs_tab = LogsTab(
                self.content_container,
                engine=self.engine,
                app_state=self.app_state,
            )
        return self._logs_tab

    @property
    def system_tab(self) -> SystemTab:
        """Lazily instantiate SystemTab on first access."""
        if self._system_tab is None:
            self._system_tab = SystemTab(
                self.content_container,
                engine=self.engine,
                app_state=self.app_state,
            )
        return self._system_tab

    def show_studio_logs(self) -> None:
        """Switch to the Forensic Logs tab and select Analytics Studio Process logs."""
        self.switch_tab("logs")
        self.logs_tab.show_studio_logs()

    def _on_studio_profile_changed(self, _path: str, _source: object) -> None:
        """Notify Studio lifecycle service when Core's active profile changes."""
        snap = self.engine.notify_studio_profile_changed(
            self.app_state.active_config_path,
            self.app_state.active_rules_path,
        )
        self.run_tab.apply_studio_state(snap)

    @property
    def settings_tab(self) -> SettingsTab:
        """Backward-compatible reference to settings editor."""
        return self.config_tab.settings_editor

    @property
    def financial_rules_tab(self) -> FinancialRulesTab:
        """Backward-compatible reference to financial rules editor."""
        return self.config_tab.rules_editor

    def switch_tab(self, tab_id: str) -> None:
        """Switch visible tab and maintain synchronicity with active state."""
        # Normalize alias tab IDs
        normalized_id = "config" if tab_id in ("settings", "rules") else tab_id

        if normalized_id == self.active_tab_id:
            # If requesting specific subtab within configuration
            if tab_id in ("settings", "rules"):
                self.config_tab.switch_subtab(tab_id)
            return

        self.active_tab_id = normalized_id

        # Update button visual styling
        for tid, btn in self.tab_buttons.items():
            if tid == normalized_id:
                btn.configure(
                    fg_color=Color.ACCENT,
                    hover_color=Color.ACC_HOV,
                    text_color="#FFFFFF",
                )
            else:
                btn.configure(
                    fg_color="transparent",
                    hover_color="#1E293B",
                    text_color="#94A3B8",
                )

        # Hide all currently instantiated views
        self.run_tab.grid_remove()
        if self._config_tab is not None:
            self._config_tab.grid_remove()
        if self._logs_tab is not None:
            self._logs_tab.grid_remove()
        if self._system_tab is not None:
            self._system_tab.grid_remove()

        # Switch views with guaranteed synchronization
        if normalized_id == "run":
            self.run_tab.grid(row=0, column=0, sticky="nsew")
            self.run_tab.ensure_config_loaded(self.app_state.active_config_path)
            self.run_tab.refresh_studio_status()
        elif normalized_id == "config":
            tab = self.config_tab
            tab.grid(row=0, column=0, sticky="nsew")
            if tab_id in ("settings", "rules"):
                tab.switch_subtab(tab_id)
            tab.ensure_loaded()
        elif normalized_id == "logs":
            tab = self.logs_tab
            tab.grid(row=0, column=0, sticky="nsew")
            tab.ensure_loaded()
        elif normalized_id == "system":
            tab = self.system_tab
            tab.grid(row=0, column=0, sticky="nsew")
            tab.ensure_loaded()

    def _on_operation_changed(self, state: OperationState, _message: str) -> None:
        """Update top-right header status badge based on AppState operation changes."""
        spec: dict[OperationState, tuple[str, str, str]] = {
            OperationState.READY: ("● Ready", "#4ADE80", "#062817"),
            OperationState.PIPELINE_RUNNING: ("● Running Pipeline...", "#818CF8", "#1E1B4B"),
            OperationState.CHECKING: ("● Checking System...", "#38BDF8", "#083344"),
            OperationState.SNAPSHOTTING: ("● Creating Snapshot...", "#F59E0B", "#451A03"),
            OperationState.RESTORING: ("● Restoring Backup...", "#F59E0B", "#451A03"),
            OperationState.ATTENTION: ("● Attention Needed", "#F59E0B", "#451A03"),
            OperationState.RECOVERY_REQUIRED: ("● Recovery Required", "#EF4444", "#450A0A"),
            OperationState.FAILED: ("● Operation Failed", "#EF4444", "#450A0A"),
        }
        text, text_col, fg_col = spec.get(state, ("● Unknown", "#94A3B8", "#1E293B"))
        if hasattr(self, "status_badge") and self.status_badge.winfo_exists():
            self.status_badge.configure(text=text, text_color=text_col, fg_color=fg_col)

    def _restore_presentation_preferences(self, ui_prefs: dict[str, object]) -> None:
        """Restore harmless presentation preferences safely."""
        last_tab = ui_prefs.get("active_tab")
        if isinstance(last_tab, str) and last_tab in ("run", "config", "logs", "system"):
            self.switch_tab(last_tab)

        last_cfg_sub = ui_prefs.get("config_subtab")
        if isinstance(last_cfg_sub, str) and last_cfg_sub in ("settings", "rules"):
            if self._config_tab is not None:
                self.config_tab.switch_subtab(last_cfg_sub)

        last_rules_domain = ui_prefs.get("rules_domain")
        if isinstance(last_rules_domain, str) and self._config_tab is not None:
            if hasattr(self.config_tab, "rules_editor"):
                self.config_tab.rules_editor.switch_subtab(last_rules_domain)

        filters = ui_prefs.get("forensic_filters")
        if isinstance(filters, dict) and self._logs_tab is not None:
            self.logs_tab.apply_preferences(ui_prefs)

    def _setup_shortcuts(self) -> None:
        """Bind high-value keyboard shortcuts for power operators."""
        self.bind_all("<Control-s>", self._on_shortcut_save)
        self.bind_all("<Control-S>", self._on_shortcut_save_as)
        self.bind_all("<Control-Shift-s>", self._on_shortcut_save_as)
        self.bind_all("<Control-Shift-S>", self._on_shortcut_save_as)
        self.bind_all("<Control-f>", self._on_shortcut_find)
        self.bind_all("<Control-r>", self._on_shortcut_refresh)
        self.bind_all("<Escape>", self._on_shortcut_escape)

    def _on_shortcut_save(self, _event: object = None) -> str:
        """Ctrl+S: Save active Settings or Financial Rules editor."""
        if self.active_tab_id == "config" and self._config_tab is not None:
            if self._config_tab.active_subtab == "settings":
                self._config_tab.settings_editor.save_config()
            elif self._config_tab.active_subtab == "rules":
                self._config_tab.rules_editor._on_save()
        return "break"

    def _on_shortcut_save_as(self, _event: object = None) -> str:
        """Ctrl+Shift+S: Save As on active Settings or Financial Rules editor."""
        if self.active_tab_id == "config" and self._config_tab is not None:
            if self._config_tab.active_subtab == "settings":
                self._config_tab.settings_editor.save_config_as()
            elif self._config_tab.active_subtab == "rules":
                self._config_tab.rules_editor._on_save_as()
        return "break"

    def _on_shortcut_find(self, _event: object = None) -> str:
        """Ctrl+F: Focus forensic search when Forensic Logs view is active."""
        if self.active_tab_id != "logs":
            self.switch_tab("logs")
        if self._logs_tab is not None:
            self._logs_tab.focus_search()
        return "break"

    def _on_shortcut_refresh(self, _event: object = None) -> str:
        """Ctrl+R: Refresh current System view or selected trace where safe."""
        if self.active_tab_id == "system" and self._system_tab is not None:
            self._system_tab.refresh_status()
        elif self.active_tab_id == "logs" and self._logs_tab is not None:
            self._logs_tab.refresh_runs()
        return "break"

    def _on_shortcut_escape(self, _event: object = None) -> str:
        """Esc: Clear search filter in Forensic Logs or unfocus entries."""
        if self.active_tab_id == "logs" and self._logs_tab is not None:
            self._logs_tab.clear_search()
        self.focus_set()
        return "break"

    def _on_close(self) -> None:
        """Safely intercept window close to confirm dirty editors and persist preferences."""
        if self._config_tab is not None:
            if (
                hasattr(self._config_tab, "settings_editor")
                and self._config_tab.settings_editor.is_dirty()
            ):
                if not self._config_tab.settings_editor.confirm_discard_changes():
                    return
            if (
                hasattr(self._config_tab, "rules_editor")
                and self._config_tab.rules_editor.is_dirty()
            ):
                if not self._config_tab.rules_editor.confirm_discard_changes():
                    return

        try:
            prefs: dict[str, object] = {
                "window_geometry": self.geometry(),
                "active_tab": self.active_tab_id,
            }
            if self._config_tab is not None:
                prefs["config_subtab"] = self._config_tab.active_subtab
                if hasattr(self._config_tab, "rules_editor"):
                    prefs["rules_domain"] = self._config_tab.rules_editor.active_subtab_id
            if self._logs_tab is not None:
                prefs["forensic_filters"] = self._logs_tab.get_filter_preferences()
            self.engine.save_ui_preferences(prefs)
        except Exception:
            pass

        stopped = False
        try:
            stopped = bool(self.engine.shutdown_studio())
        except Exception:
            stopped = False

        if not stopped:
            messagebox.showwarning(
                "Analytics Studio Busy",
                "Analytics Studio is currently running a Core pipeline refresh. "
                "Please wait for it to finish before closing PFETL Core.",
            )
            return

        self.destroy()


def main() -> None:
    """Initialize and run the CustomTkinter desktop user interface."""
    app = DesktopApp()
    app.mainloop()


if __name__ == "__main__":
    main()
