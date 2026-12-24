"""Run Tab component for orchestrating ETL pipelines and backups.

Owns
----
- RunTab: Primary execution dashboard for running pipelines, managing database snapshots,
  restoring backups, and viewing live logs and progress.
- Two-way state synchronization with AppState.

Does not own
-------------
- TOML settings editing and field serialization (owned by settings_tab).
- Backend pipeline execution (owned by application.pipeline).
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from tkinter import filedialog
from typing import Any

# Exception TYP-003 [THIRD_PARTY_TYPING_GAP]: customtkinter lacks py.typed marker and complete stubs
import customtkinter as ctk  # type: ignore[import-untyped]

from personal_finance_etl.application.facade import PersonalFinanceEngine
from personal_finance_etl.contracts.observability import (
    DiagnosticSeverity,
    EventCode,
    EventOutcome,
    ObservabilityEvent,
    PresentationKind,
)
from personal_finance_etl.contracts.studio import StudioStateSnapshot, StudioStatus
from personal_finance_etl.presentation.desktop.background_tasks import get_background_runner
from personal_finance_etl.presentation.desktop.base_tab import BaseEngineTab
from personal_finance_etl.presentation.desktop.state import AppState, OperationState
from personal_finance_etl.presentation.desktop.theme import Color

__all__ = ["RunTab"]


class RunTab(BaseEngineTab):  # pylint: disable=too-many-instance-attributes
    """Unified Control Panel for the ETL, Benchmark, and Quant Engines."""

    def __init__(
        self,
        parent: ctk.CTk | ctk.CTkFrame,
        engine: PersonalFinanceEngine | None = None,
        app_state: AppState | None = None,
        on_config_changed: Callable[[str], None] | None = None,
        on_show_studio_logs: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)

        self.engine = engine or PersonalFinanceEngine()
        self.app_state = app_state
        self.on_config_changed = on_config_changed
        self.on_show_studio_logs = on_show_studio_logs
        self._run_btn_text = "▶  Run Pipeline"
        self._studio_poll_job: str | None = None
        self._studio_exe_map: dict[str, str | None] = {}

        recents_cfg = self.engine.get_recent_configs()
        recents_rules = self.engine.get_recent_rules()

        initial_cfg = (
            self.app_state.active_config_path
            if self.app_state
            else (recents_cfg[0] if recents_cfg else "")
        )
        initial_rules = (
            self.app_state.active_rules_path
            if self.app_state
            else (recents_rules[0] if recents_rules else "")
        )

        self.config_path_var = ctk.StringVar(value=initial_cfg)
        self.rules_path_var = ctk.StringVar(value=initial_rules)

        self._build_header()
        self._build_log_panel()
        self._configure_log_tags()

        if self.app_state is not None:
            self.app_state.subscribe_config(self._on_external_config_changed)
            self.app_state.subscribe_rules(self._on_external_rules_changed)
            self.app_state.subscribe_operation(self._on_operation_changed)

    def _on_external_config_changed(self, path: str, source: Any) -> None:
        """Handle active config update originating from another tab or state."""
        if source is self:
            return
        self.set_config_path(path)

    def _on_external_rules_changed(self, path: str, source: Any) -> None:
        """Handle active rules update originating from another tab or state."""
        if source is self:
            return
        if not path:
            return
        self.rules_path_var.set(path)
        recents = self.engine.get_recent_rules()
        if hasattr(self, "rules_combo") and recents:
            self.rules_combo.configure(values=recents)

    def set_config_path(self, path: str) -> None:
        """Update active configuration path externally (e.g. from Settings tab)."""
        if not path:
            return
        self.config_path_var.set(path)
        recents = self.engine.get_recent_configs()
        if hasattr(self, "cfg_combo") and recents:
            self.cfg_combo.configure(values=recents)
        self._on_config_selected(path, notify=False)

    def ensure_config_loaded(self, path: str) -> None:
        """Ensure the specified configuration is reflected in the active selection."""
        if path and path != self.config_path_var.get():
            self.set_config_path(path)

    def _build_header(self) -> None:
        """Construct the top control header including paths, actions, and mission banner."""
        hdr_container = ctk.CTkFrame(self, fg_color="transparent")
        hdr_container.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 6))
        hdr_container.grid_columnconfigure(0, weight=1)

        # Control Card
        card = ctk.CTkFrame(
            hdr_container,
            fg_color="#101624",
            border_color=Color.BORDER,
            border_width=1,
            corner_radius=8,
        )
        card.grid(row=0, column=0, sticky="ew")
        card.grid_columnconfigure(0, weight=3)  # Left column (Paths)
        card.grid_columnconfigure(1, weight=1)  # Right column (Action buttons)

        self._build_path_inputs(card)
        self._build_action_buttons(card)
        self._build_studio_strip(hdr_container)
        self._build_info_box(hdr_container)

    def _build_path_inputs(self, card: ctk.CTkFrame) -> None:
        """Render configuration and rules path selectors in the control card."""
        left_col = ctk.CTkFrame(card, fg_color="transparent")
        left_col.grid(row=0, column=0, padx=(12, 12), pady=12, sticky="nsew")
        left_col.grid_columnconfigure(1, weight=1)

        # ── Pipeline Config Row ──────────────────────────────────
        ctk.CTkLabel(
            left_col,
            text="Pipeline Config",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color="#7DD3FC",
            fg_color="#0E2235",
            corner_radius=4,
            width=100,
            anchor="center",
        ).grid(row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 8), ipady=4, ipadx=6)

        recents = self.engine.get_recent_configs()
        self.cfg_combo = ctk.CTkComboBox(
            left_col,
            variable=self.config_path_var,
            values=recents if recents else [""],
            height=32,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            fg_color="#080C14",
            border_color=Color.BORDER,
            border_width=1,
            corner_radius=5,
            command=self._on_combo_config_select,
        )
        self.cfg_combo.grid(row=0, column=1, sticky="ew", padx=(0, 8), pady=(0, 8))

        ctk.CTkButton(
            left_col,
            text="Browse…",
            width=72,
            height=32,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            fg_color="#1E293B",
            hover_color="#334155",
            border_width=1,
            border_color=Color.BORDER,
            corner_radius=5,
            command=lambda: self._select_file(self.config_path_var, "TOML", "*.toml"),
        ).grid(row=0, column=2, pady=(0, 8))

        # ── Financial Rules Row ──────────────────────────────────
        ctk.CTkLabel(
            left_col,
            text="Financial Rules",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color="#86EFAC",
            fg_color="#0E2318",
            corner_radius=4,
            width=100,
            anchor="center",
        ).grid(row=1, column=0, sticky="w", padx=(0, 8), ipady=4, ipadx=6)

        recent_rules = self.engine.get_recent_rules()
        self.rules_combo = ctk.CTkComboBox(
            left_col,
            variable=self.rules_path_var,
            values=recent_rules if recent_rules else [""],
            height=32,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            fg_color="#080C14",
            border_color=Color.BORDER,
            border_width=1,
            corner_radius=5,
            command=self._on_combo_rules_select,
        )
        self.rules_combo.grid(row=1, column=1, sticky="ew", padx=(0, 8))

        ctk.CTkButton(
            left_col,
            text="Browse…",
            width=72,
            height=32,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            fg_color="#1E293B",
            hover_color="#334155",
            border_width=1,
            border_color=Color.BORDER,
            corner_radius=5,
            command=lambda: self._select_file(self.rules_path_var, "Rules TOML", "*.toml"),
        ).grid(row=1, column=2)

    def _build_action_buttons(self, card: ctk.CTkFrame) -> None:
        """Render execution and snapshot action buttons."""
        right_col = ctk.CTkFrame(card, fg_color="transparent")
        right_col.grid(row=0, column=1, padx=(0, 12), pady=12, sticky="nsew")
        right_col.grid_columnconfigure(0, weight=1)
        right_col.grid_columnconfigure(1, weight=1)

        # Main Run Button spanning top
        self.run_btn = ctk.CTkButton(
            right_col,
            text=self._run_btn_text,
            height=34,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            fg_color=Color.ACCENT,
            hover_color=Color.ACC_HOV,
            corner_radius=6,
            command=self._start_pipeline,
        )
        self.run_btn.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))

        # Secondary Buttons side by side
        self.snapshot_btn = ctk.CTkButton(
            right_col,
            text="📸 Snapshot",
            height=30,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            fg_color="#1E293B",
            hover_color="#334155",
            border_width=1,
            border_color=Color.BORDER,
            corner_radius=5,
            command=self._snapshot_db,
        )
        self.snapshot_btn.grid(row=1, column=0, sticky="ew", padx=(0, 4))

        self.restore_btn = ctk.CTkButton(
            right_col,
            text="♻ Restore",
            height=30,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            fg_color="#1E293B",
            hover_color="#334155",
            border_width=1,
            border_color=Color.BORDER,
            corner_radius=5,
            command=self._restore_db,
        )
        self.restore_btn.grid(row=1, column=1, sticky="ew", padx=(4, 0))

    def _build_studio_strip(self, hdr_container: ctk.CTkFrame) -> None:
        """Render a compact Analytics Studio companion strip matched to RunTab."""
        strip = ctk.CTkFrame(
            hdr_container,
            fg_color="#101624",
            border_color=Color.BORDER,
            border_width=1,
            corner_radius=8,
        )
        strip.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        strip.grid_columnconfigure(2, weight=1)

        ctk.CTkLabel(
            strip,
            text="Analytics Studio",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color="#C4B5FD",
            fg_color="#1E1B4B",
            corner_radius=4,
            width=100,
            anchor="center",
        ).grid(row=0, column=0, padx=(12, 8), pady=8, ipady=4, ipadx=6)

        self.run_studio_badge = ctk.CTkLabel(
            strip,
            text="● Stopped",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color="#94A3B8",
            fg_color="#151D2E",
            corner_radius=4,
        )
        self.run_studio_badge.grid(row=0, column=1, padx=(0, 8), pady=8, ipady=2, ipadx=8)

        self.run_studio_detail = ctk.CTkLabel(
            strip,
            text="Companion server ready to launch alongside pipeline",
            font=ctk.CTkFont(family="Consolas", size=10),
            text_color="#64748B",
            anchor="w",
        )
        self.run_studio_detail.grid(row=0, column=2, sticky="ew", padx=(0, 8), pady=8)

        btn_box = ctk.CTkFrame(strip, fg_color="transparent")
        btn_box.grid(row=0, column=3, padx=(0, 12), pady=8, sticky="e")

        self.run_studio_start_btn = ctk.CTkButton(
            btn_box,
            text="▶ Start Studio",
            width=108,
            height=26,
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            fg_color=Color.ACCENT,
            hover_color=Color.ACC_HOV,
            corner_radius=5,
            command=self._start_studio,
        )
        self.run_studio_start_btn.pack(side="left", padx=(0, 5))

        self.run_studio_open_btn = ctk.CTkButton(
            btn_box,
            text="🌐 Open",
            width=74,
            height=26,
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            fg_color="#065F46",
            hover_color="#047857",
            corner_radius=5,
            command=self._open_studio,
            state="disabled",
        )
        self.run_studio_open_btn.pack(side="left", padx=(0, 5))

        self.run_studio_restart_btn = ctk.CTkButton(
            btn_box,
            text="↻ Restart",
            width=78,
            height=26,
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            fg_color="#1E293B",
            hover_color="#334155",
            corner_radius=5,
            command=self._restart_studio,
            state="disabled",
        )
        self.run_studio_restart_btn.pack(side="left", padx=(0, 5))

        self.run_studio_stop_btn = ctk.CTkButton(
            btn_box,
            text="■ Stop",
            width=68,
            height=26,
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            fg_color="#7F1D1D",
            hover_color="#991B1B",
            corner_radius=5,
            command=self._stop_studio,
            state="disabled",
        )
        self.run_studio_stop_btn.pack(side="left", padx=(0, 5))

        self.run_studio_logs_btn = ctk.CTkButton(
            btn_box,
            text="Logs",
            width=54,
            height=26,
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            fg_color="#1E293B",
            hover_color="#334155",
            corner_radius=5,
            command=self._show_studio_logs,
        )
        self.run_studio_logs_btn.pack(side="left")

        # Row 1: Inline Executable Selector & Global CLI Preference
        exe_row = ctk.CTkFrame(strip, fg_color="transparent")
        exe_row.grid(row=1, column=0, columnspan=4, sticky="ew", padx=12, pady=(0, 8))
        exe_row.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            exe_row,
            text="Executable",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color="#94A3B8",
            width=100,
            anchor="w",
        ).grid(row=0, column=0, padx=(0, 8), sticky="w")

        self.run_studio_exe_var = ctk.StringVar(value="Auto (Global CLI / Installed)")
        self.run_studio_exe_menu = ctk.CTkOptionMenu(
            exe_row,
            variable=self.run_studio_exe_var,
            values=["Auto (Global CLI / Installed)"],
            height=26,
            font=ctk.CTkFont(family="Segoe UI", size=10),
            fg_color="#080C14",
            button_color="#1E293B",
            button_hover_color="#334155",
            command=self._on_studio_exe_selected,
        )
        self.run_studio_exe_menu.grid(row=0, column=1, sticky="ew", padx=(0, 6))

        self.run_studio_browse_btn = ctk.CTkButton(
            exe_row,
            text="Browse…",
            width=72,
            height=26,
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            fg_color="#1E293B",
            hover_color="#334155",
            border_width=1,
            border_color=Color.BORDER,
            corner_radius=5,
            command=self._browse_studio_executable,
        )
        self.run_studio_browse_btn.grid(row=0, column=2, padx=(0, 10))

        self.run_studio_global_cli_var = ctk.BooleanVar(
            value=self.engine.get_studio_prefer_global_cli()
        )
        self.run_studio_global_cli_chk = ctk.CTkCheckBox(
            exe_row,
            text="Prefer global CLI (PyPI)",
            variable=self.run_studio_global_cli_var,
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color="#CBD5E1",
            checkbox_width=16,
            checkbox_height=16,
            command=self._on_studio_global_cli_toggled,
        )
        self.run_studio_global_cli_chk.grid(row=0, column=3, sticky="e")

        self._reload_studio_exe_menu()
        self.apply_studio_state(self.engine.get_studio_state())

    def _start_studio(self) -> None:
        """Launch Analytics Studio using the active config and rules in RunTab."""
        snap = self.engine.start_studio(self.config_path_var.get(), self.rules_path_var.get())
        self.apply_studio_state(snap)
        self._schedule_studio_poll()

    def _stop_studio(self) -> None:
        """Stop the owned Analytics Studio process."""
        snap = self.engine.stop_studio()
        self.apply_studio_state(snap)

    def _restart_studio(self) -> None:
        """Restart Analytics Studio with the active config and rules in RunTab."""
        snap = self.engine.restart_studio(self.config_path_var.get(), self.rules_path_var.get())
        self.apply_studio_state(snap)
        self._schedule_studio_poll()

    def _open_studio(self) -> None:
        """Open the running Analytics Studio URL in the browser."""
        if not self.engine.open_studio():
            self.refresh_studio_status()

    def _show_studio_logs(self) -> None:
        """Navigate to the Analytics Studio process logs view."""
        if self.on_show_studio_logs is not None:
            self.on_show_studio_logs()

    def _reload_studio_exe_menu(self) -> None:
        """Populate the Studio executable dropdown from discovered and remembered paths."""
        auto_label = "Auto (Global CLI / Installed)"
        self._studio_exe_map = {auto_label: None}
        values = [auto_label]
        active = self.engine.get_active_studio_executable()
        active_norm = os.path.normcase(os.path.abspath(active)) if active else None
        selected_label = auto_label

        for item in self.engine.discover_studio_executables():
            self._studio_exe_map[item.label] = item.executable_path
            values.append(item.label)
            if (
                active_norm is not None
                and os.path.normcase(os.path.abspath(item.executable_path)) == active_norm
            ):
                selected_label = item.label

        self.run_studio_exe_menu.configure(values=values)
        self.run_studio_exe_var.set(selected_label)

    def _on_studio_exe_selected(self, selection: str) -> None:
        """Persist user selection of Auto vs a remembered Studio executable path."""
        chosen = self._studio_exe_map.get(selection)
        self.engine.set_active_studio_executable(chosen)

    def _browse_studio_executable(self) -> None:
        """Open file dialog to select and remember a Studio executable."""
        filetypes = (
            [("Executable / Script", "*.exe;*.bat;*.cmd"), ("All files", "*.*")]
            if sys.platform == "win32"
            else [("All files", "*")]
        )
        selected = filedialog.askopenfilename(
            title="Select PFETL Analytics Studio Executable",
            filetypes=filetypes,
        )
        if selected:
            self.engine.set_active_studio_executable(selected)
            self._reload_studio_exe_menu()

    def _on_studio_global_cli_toggled(self) -> None:
        """Persist global PyPI CLI preference flag."""
        self.engine.set_studio_prefer_global_cli(bool(self.run_studio_global_cli_var.get()))

    def refresh_studio_status(self) -> None:
        """Refresh the compact Studio strip from engine state."""
        snap = self.engine.get_studio_state()
        self.apply_studio_state(snap)
        if snap.status in (StudioStatus.STARTING, StudioStatus.READY, StudioStatus.STOPPING):
            self._schedule_studio_poll()

    def _schedule_studio_poll(self) -> None:
        """Schedule a single bounded status poll while Studio is active."""
        if os.environ.get("PYTEST_CURRENT_TEST") or self._studio_poll_job is not None:
            return

        def _poll() -> None:
            self._studio_poll_job = None
            if not self.winfo_exists():
                return
            snap = self.engine.get_studio_state()
            self.apply_studio_state(snap)
            if snap.status in (StudioStatus.STARTING, StudioStatus.READY, StudioStatus.STOPPING):
                self._schedule_studio_poll()

        try:
            if self.winfo_exists():
                self._studio_poll_job = self.after(500, _poll)
        except Exception:  # pylint: disable=broad-exception-caught
            self._studio_poll_job = None

    def apply_studio_state(self, snapshot: StudioStateSnapshot) -> None:
        """Update the RunTab Studio strip badges, buttons, and detail text."""
        pipeline_locked = (
            self.app_state is not None
            and self.app_state.operation_state == OperationState.PIPELINE_RUNNING
        )
        status = snapshot.status
        if status == StudioStatus.READY and snapshot.runtime is not None:
            endpoint = f"{snapshot.runtime.host}:{snapshot.runtime.port}"
            if snapshot.restart_required:
                badge_text, text_col, fg_col = (
                    f"▲ Ready · {endpoint} · Restart required",
                    "#FBBF24",
                    "#2D1E04",
                )
            elif pipeline_locked:
                badge_text, text_col, fg_col = (
                    f"● Ready · {endpoint} · Analytics locked",
                    "#FBBF24",
                    "#2D1E04",
                )
            else:
                badge_text, text_col, fg_col = f"● Ready · {endpoint}", "#4ADE80", "#062817"
            if snapshot.error_message:
                detail = snapshot.error_message
                detail_col = "#FBBF24"
            else:
                detail = f"v{snapshot.runtime.version} (PID {snapshot.runtime.pid})"
                detail_col = "#64748B"
        elif status == StudioStatus.STARTING:
            badge_text, text_col, fg_col = "● Starting...", "#38BDF8", "#083344"
            detail, detail_col = "Waiting for /healthz readiness...", "#64748B"
        elif status == StudioStatus.STOPPING:
            badge_text, text_col, fg_col = "● Stopping...", "#F59E0B", "#451A03"
            detail, detail_col = "Shutting down Studio server...", "#64748B"
        elif status == StudioStatus.FAILED:
            badge_text, text_col, fg_col = "✖ Failed", "#F87171", "#2E0B0B"
            detail = snapshot.error_message or "Studio failed to start."
            detail_col = "#F87171"
        else:
            badge_text, text_col, fg_col = "● Stopped", "#94A3B8", "#151D2E"
            detail, detail_col = "Companion server ready to launch alongside pipeline", "#64748B"

        self.run_studio_badge.configure(text=badge_text, text_color=text_col, fg_color=fg_col)
        self.run_studio_detail.configure(text=detail, text_color=detail_col)

        if status == StudioStatus.STOPPED:
            self.run_studio_start_btn.configure(state="normal", text="▶ Start Studio")
            self.run_studio_open_btn.configure(state="disabled")
            self.run_studio_restart_btn.configure(state="disabled")
            self.run_studio_stop_btn.configure(state="disabled", text="■ Stop")
        elif status == StudioStatus.STARTING:
            self.run_studio_start_btn.configure(state="disabled", text="▶ Start Studio")
            self.run_studio_open_btn.configure(state="disabled")
            self.run_studio_restart_btn.configure(state="disabled")
            self.run_studio_stop_btn.configure(state="normal", text="✖ Cancel")
        elif status == StudioStatus.READY:
            self.run_studio_start_btn.configure(state="disabled", text="▶ Start Studio")
            self.run_studio_open_btn.configure(state="normal")
            self.run_studio_restart_btn.configure(state="normal")
            self.run_studio_stop_btn.configure(state="normal", text="■ Stop")
        elif status == StudioStatus.STOPPING:
            self.run_studio_start_btn.configure(state="disabled", text="▶ Start Studio")
            self.run_studio_open_btn.configure(state="disabled")
            self.run_studio_restart_btn.configure(state="disabled")
            self.run_studio_stop_btn.configure(state="disabled", text="■ Stop")
        else:  # FAILED
            self.run_studio_start_btn.configure(state="normal", text="↻ Retry")
            self.run_studio_open_btn.configure(state="disabled")
            self.run_studio_restart_btn.configure(state="disabled")
            self.run_studio_stop_btn.configure(state="disabled", text="■ Stop")

    def _build_info_box(self, hdr_container: ctk.CTkFrame) -> None:
        """Render informational mission banner."""
        info = ctk.CTkFrame(
            hdr_container,
            fg_color="#090D15",
            border_color=Color.BORDER,
            border_width=1,
            corner_radius=6,
        )
        info.grid(row=2, column=0, sticky="ew", pady=(8, 0))

        info_text = (
            "Preserve financial evidence  •  Canonicalize meaning  •  Reconstruct state  •  "
            "Reconcile against reality  •  Support decisions across Investments, Tax, Household, and FIRE."
        )
        ctk.CTkLabel(
            info,
            text=info_text,
            font=ctk.CTkFont(family="Segoe UI", size=9),
            text_color="#64748B",
            justify="center",
            anchor="center",
        ).pack(padx=10, pady=5)

    def _build_log_panel(self) -> None:
        """Construct the progress bar, telemetry header, and scrollable log text box panel."""
        panel = ctk.CTkFrame(self, fg_color=Color.BG, corner_radius=0)
        panel.grid(row=1, column=0, sticky="nsew", padx=14, pady=(6, 12))
        panel.grid_columnconfigure(0, weight=1)
        panel.grid_rowconfigure(1, weight=1)

        # Telemetry Bar
        tel_bar = ctk.CTkFrame(panel, fg_color="transparent")
        tel_bar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        tel_bar.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            tel_bar,
            text="Console Telemetry",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color="#94A3B8",
        ).grid(row=0, column=0, sticky="w", padx=(2, 10))

        prog_box = ctk.CTkFrame(tel_bar, fg_color="transparent")
        prog_box.grid(row=0, column=1, sticky="ew", padx=(0, 10))
        prog_box.grid_columnconfigure(0, weight=1)

        self.progress = ctk.CTkProgressBar(
            prog_box,
            height=4,
            corner_radius=2,
            fg_color="#1E293B",
            progress_color=Color.ACCENT,
        )
        self.progress.grid(row=0, column=0, sticky="ew")
        self.progress.set(0)

        self.pct_label = ctk.CTkLabel(
            prog_box,
            text="0%",
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color="#94A3B8",
            width=36,
            anchor="e",
        )
        self.pct_label.grid(row=0, column=1, padx=(6, 0))

        # Clear Console button
        ctk.CTkButton(
            tel_bar,
            text="Clear",
            width=50,
            height=24,
            font=ctk.CTkFont(family="Segoe UI", size=10),
            fg_color="#1E293B",
            hover_color="#334155",
            corner_radius=4,
            command=self._clear_console,
        ).grid(row=0, column=2, sticky="e")

        # Monospace Log Console
        self.status_log = ctk.CTkTextbox(
            panel,
            font=ctk.CTkFont(family="Consolas", size=11),
            fg_color=Color.LOG_BG,
            border_color=Color.BORDER,
            border_width=1,
            corner_radius=6,
            state="disabled",
            wrap="word",
        )
        self.status_log.grid(row=1, column=0, sticky="nsew")

    def _clear_console(self) -> None:
        """Clear the text contents of the status console."""
        self.status_log.configure(state="normal")
        self.status_log.delete("1.0", "end")
        self.status_log.configure(state="disabled")

    def _on_combo_config_select(self, path: str) -> None:
        """Handle config selection from dropdown."""
        self._on_config_selected(path, notify=True)

    def _on_combo_rules_select(self, path: str) -> None:
        """Handle rules selection from dropdown."""
        if path:
            self.engine.add_recent_rules(path)
            if self.app_state is not None:
                self.app_state.set_active_rules(path, source=self)

    def _on_config_selected(self, path: str, notify: bool = True) -> None:
        """Handle user selection of configuration file and validate syntax."""
        if not path:
            return
        if not self.engine.validate_config(path):
            self.handle_status(
                self.run_btn,
                ObservabilityEvent.create(
                    event_code=EventCode.GENERIC_DIAGNOSTIC,
                    message=f"Failed to load config from {path}",
                    progress=0.0,
                    severity=DiagnosticSeverity.ERROR,
                    outcome=EventOutcome.FAILED,
                    presentation_kind=PresentationKind.FAILURE,
                ),
            )
        else:
            self.engine.add_recent_config(path)
            if notify and self.app_state is not None:
                self.app_state.set_active_config(path, source=self)
            if notify and self.on_config_changed:
                self.on_config_changed(path)

    def _select_file(
        self, str_var: ctk.StringVar, type_name: str = "TOML", ext: str = "*.toml"
    ) -> None:
        """Open native file dialog to pick a configuration file."""
        path = filedialog.askopenfilename(
            title=f"Select {type_name} Config",
            filetypes=[(f"{type_name} files", ext), ("All files", "*.*")],
        )
        if path:
            str_var.set(path)
            if type_name == "TOML":
                self._on_config_selected(path, notify=True)
            else:
                self.engine.add_recent_rules(path)
                if self.app_state is not None:
                    self.app_state.set_active_rules(path, source=self)

    def _on_operation_changed(self, state: OperationState, _message: str) -> None:
        """Update button enablement based on AppState operational lifecycle state."""
        if hasattr(self, "run_studio_badge") and self.run_studio_badge.winfo_exists():
            self.apply_studio_state(self.engine.get_studio_state())
        busy = self.app_state.is_busy() if self.app_state else False
        can_run = self.app_state.can_run_pipeline() if self.app_state else True
        can_snap = self.app_state.can_snapshot() if self.app_state else True
        can_rest = self.app_state.can_restore() if self.app_state else True

        if hasattr(self, "run_btn") and self.run_btn.winfo_exists():
            if state == OperationState.PIPELINE_RUNNING:
                self.run_btn.configure(state="disabled", text="Running...")
            else:
                self.run_btn.configure(
                    state="normal" if can_run and not busy else "disabled",
                    text=self._run_btn_text,
                )
        if hasattr(self, "snapshot_btn") and self.snapshot_btn.winfo_exists():
            if state == OperationState.SNAPSHOTTING:
                self.snapshot_btn.configure(state="disabled", text="Snapshotting...")
            else:
                self.snapshot_btn.configure(
                    state="normal" if can_snap and not busy else "disabled",
                    text="📸  Take Snapshot",
                )
        if hasattr(self, "restore_btn") and self.restore_btn.winfo_exists():
            if state == OperationState.RESTORING:
                self.restore_btn.configure(state="disabled", text="Restoring...")
            else:
                self.restore_btn.configure(
                    state="normal" if can_rest and not busy else "disabled",
                    text="🔄  Restore Backup",
                )

    def _guard_studio_refresh(self, action_label: str) -> bool:
        """Return True and emit a warning if Studio holds the refresh interlock."""
        if not self.engine.is_studio_refresh_in_progress():
            return False
        self.handle_status(
            self.run_btn,
            ObservabilityEvent.create(
                event_code=EventCode.GENERIC_DIAGNOSTIC,
                message=(
                    f"Cannot {action_label} while Analytics Studio is running a Core pipeline "
                    "refresh. Wait for it to finish and try again."
                ),
                progress=0.0,
                severity=DiagnosticSeverity.WARNING,
                outcome=EventOutcome.FAILED,
                presentation_kind=PresentationKind.WARNING,
            ),
        )
        return True

    def _start_pipeline(self) -> None:
        """Initiate asynchronous pipeline execution from the desktop UI tab."""
        if self._guard_studio_refresh("start the pipeline"):
            return
        if self.app_state is not None:
            self.app_state.set_operation(OperationState.PIPELINE_RUNNING, "Pipeline running...")
        self.run_btn.configure(state="disabled", text="Running...")
        self._clear_console()

        self.engine.run_pipeline_async(
            config_path=self.config_path_var.get(),
            rules_path=self.rules_path_var.get(),
            on_status=lambda status: self.handle_status(self.run_btn, status),
        )

    def _snapshot_db(self) -> None:
        """Trigger an instant database snapshot backup asynchronously."""
        if self._guard_studio_refresh("create a snapshot"):
            return
        cfg_path = self.config_path_var.get()
        if not cfg_path:
            return

        if self.app_state is not None:
            self.app_state.set_operation(
                OperationState.SNAPSHOTTING, "Creating database snapshot..."
            )

        def _worker() -> str | None:
            return self.engine.snapshot_database(cfg_path)

        def _on_success(snap_path: str | None) -> None:
            if snap_path:
                self.handle_status(
                    self.run_btn,
                    ObservabilityEvent.create(
                        event_code=EventCode.RECOVERY_SNAPSHOT,
                        message=f"Database snapshot created at: {snap_path}",
                        progress=1.0,
                        severity=DiagnosticSeverity.INFO,
                        outcome=EventOutcome.COMPLETED,
                        presentation_kind=PresentationKind.SUCCESS,
                    ),
                )
                if self.app_state is not None:
                    self.app_state.set_operation(OperationState.READY)
            else:
                self.handle_status(
                    self.run_btn,
                    ObservabilityEvent.create(
                        event_code=EventCode.RECOVERY_SNAPSHOT,
                        message="Database file does not exist yet. Run the pipeline first.",
                        progress=0.0,
                        severity=DiagnosticSeverity.WARNING,
                        outcome=EventOutcome.FAILED,
                        presentation_kind=PresentationKind.FAILURE,
                    ),
                )
                if self.app_state is not None:
                    self.app_state.set_operation(
                        OperationState.ATTENTION, "Snapshot skipped: Database not found"
                    )

        def _on_error(exc: Exception) -> None:
            self.handle_status(
                self.run_btn,
                ObservabilityEvent.create(
                    event_code=EventCode.RECOVERY_SNAPSHOT,
                    message=f"Failed to create snapshot: {exc}",
                    progress=0.0,
                    severity=DiagnosticSeverity.ERROR,
                    outcome=EventOutcome.FAILED,
                    presentation_kind=PresentationKind.FAILURE,
                ),
            )
            if self.app_state is not None:
                self.app_state.set_operation(OperationState.FAILED, f"Snapshot failed: {exc}")

        def _on_finally() -> None:
            if hasattr(self, "snapshot_btn") and self.snapshot_btn.winfo_exists():
                self.snapshot_btn.configure(state="normal", text="📸  Take Snapshot")

        get_background_runner().run(
            _worker,
            on_success=_on_success,
            on_error=_on_error,
            on_finally=_on_finally,
            parent_widget=self,
        )

    def _restore_db(self) -> None:
        """Prompt user for snapshot archive and initiate database restoration asynchronously."""
        if self._guard_studio_refresh("restore a snapshot"):
            return
        zip_path = filedialog.askopenfilename(
            title="Select Snapshot ZIP",
            filetypes=[("Zip files", "*.zip")],
        )
        if not zip_path:
            return

        cfg_path = self.config_path_var.get()
        if self.app_state is not None:
            self.app_state.set_operation(OperationState.RESTORING, "Restoring database backup...")

        def _worker() -> bool:
            return self.engine.restore_database(cfg_path, zip_path)

        def _on_success(success: bool) -> None:
            msg = (
                "Database snapshot restored successfully."
                if success
                else "Failed to restore snapshot."
            )
            self.handle_status(
                self.run_btn,
                ObservabilityEvent.create(
                    event_code=EventCode.RECOVERY_RESTORE,
                    message=msg,
                    progress=1.0 if success else 0.0,
                    severity=(DiagnosticSeverity.INFO if success else DiagnosticSeverity.ERROR),
                    outcome=(EventOutcome.COMPLETED if success else EventOutcome.FAILED),
                    presentation_kind=(
                        PresentationKind.SUCCESS if success else PresentationKind.FAILURE
                    ),
                ),
            )
            if self.app_state is not None:
                if success:
                    self.app_state.set_operation(OperationState.READY)
                else:
                    self.app_state.set_operation(OperationState.RECOVERY_REQUIRED, "Restore failed")

        def _on_error(exc: Exception) -> None:
            self.handle_status(
                self.run_btn,
                ObservabilityEvent.create(
                    event_code=EventCode.RECOVERY_RESTORE,
                    message=f"Unexpected error restoring snapshot: {exc}",
                    progress=0.0,
                    severity=DiagnosticSeverity.ERROR,
                    outcome=EventOutcome.FAILED,
                    presentation_kind=PresentationKind.FAILURE,
                ),
            )
            if self.app_state is not None:
                self.app_state.set_operation(OperationState.FAILED, f"Restore failed: {exc}")

        def _on_finally() -> None:
            if hasattr(self, "restore_btn") and self.restore_btn.winfo_exists():
                self.restore_btn.configure(state="normal", text="🔄  Restore Backup")

        get_background_runner().run(
            _worker,
            on_success=_on_success,
            on_error=_on_error,
            on_finally=_on_finally,
            parent_widget=self,
        )
