"""ServiceContainer composition root assembling dependencies across layers.

Owns
----
- ServiceContainer: Factory and composition root wiring configuration, storage, control plane,
  backup managers, pipeline orchestrators, and application façades.
- Providing standardized dependency injection for headless tests, CLI, and GUI presentation.

Does not own
-------------
- Financial calculations or business rules (owned by domain.*).
- Execution lifecycle or pipeline stage coordination (owned by application.pipeline).
- Direct UI interaction or rendering (owned by presentation.*).
"""

from __future__ import annotations

import queue
from typing import cast

from personal_finance_etl.application.facade import PersonalFinanceEngine
from personal_finance_etl.application.operator import OperatorService
from personal_finance_etl.application.pipeline.orchestrator import ETLOrchestrator
from personal_finance_etl.application.studio import StudioLifecycleService
from personal_finance_etl.application.vault import VaultSyncService
from personal_finance_etl.config.financial_rules import FinancialRules
from personal_finance_etl.config.settings import Settings
from personal_finance_etl.contracts.event_transport import EventQueue
from personal_finance_etl.contracts.observability import ObservabilityEvent
from personal_finance_etl.contracts.operator import OperatorInspector
from personal_finance_etl.contracts.studio import StudioProcessController
from personal_finance_etl.infrastructure.control_plane.facade import ControlPlane
from personal_finance_etl.infrastructure.operator import LocalOperatorInspector
from personal_finance_etl.infrastructure.preferences import PreferencesManager
from personal_finance_etl.infrastructure.recovery.backup import SystemBackupManager
from personal_finance_etl.infrastructure.studio import StudioProcessService
from personal_finance_etl.infrastructure.warehouse.connection import DuckDBManager

__all__ = ["ServiceContainer"]


class _NullEventQueue:
    """Fallback in-memory queue satisfying EventQueue protocol when no queue is provided."""

    def __init__(self) -> None:
        self._q: queue.Queue[ObservabilityEvent] = queue.Queue()

    def put(
        self,
        status: ObservabilityEvent,
        block: bool = True,
        timeout: float | None = None,
    ) -> None:
        """Enqueue status message into fallback internal queue."""
        self._q.put(status, block=block, timeout=timeout)


class ServiceContainer:
    """Composition Root responsible for resolving and instantiating application dependencies."""

    def __init__(
        self,
        default_config_path: str = "config.toml",
        default_rules_path: str = "",
    ) -> None:
        self.default_config_path = default_config_path
        self.default_rules_path = default_rules_path
        self._prefs = PreferencesManager()

    def get_preferences_manager(self) -> PreferencesManager:
        """Resolve the active PreferencesManager."""
        return self._prefs

    def create_settings(self, config_path: str | None = None) -> Settings:
        """Resolve and parse Settings from TOML path."""
        target_path = config_path or self.default_config_path
        if target_path:
            self._prefs.add_recent_config(target_path)
        return Settings.from_toml(target_path) if target_path else Settings()

    def create_rules(self, rules_path: str | None = None) -> FinancialRules | None:
        """Resolve and parse FinancialRules from TOML path if provided."""
        target_path = rules_path or self.default_rules_path
        if target_path:
            self._prefs.add_recent_rules(target_path)
        return FinancialRules.from_toml(target_path) if target_path else None

    def create_duckdb_manager(self, cfg: Settings) -> DuckDBManager:
        """Instantiate a DuckDBManager bound to the configured database path."""
        return DuckDBManager(
            cfg.database.target_db_base_path,
            cfg.database.target_db_name,
            threads=cfg.performance.duckdb_threads,
        )

    def create_control_plane(self, cfg: Settings) -> ControlPlane:
        """Instantiate a ControlPlane bound to the configured SQLite document store."""
        return ControlPlane(cfg.database.target_db_base_path, cfg.database.raw_document_store_name)

    def create_backup_manager(self, cfg: Settings) -> SystemBackupManager:
        """Instantiate a SystemBackupManager bound to the active DuckDB and SQLite pair."""
        return SystemBackupManager(
            cfg.database.target_db_base_path,
            sqlite_db_name=cfg.database.raw_document_store_name,
            duckdb_name=cfg.database.target_db_name,
        )

    def create_orchestrator(
        self,
        config_path: str | None = None,
        rules_path: str | None = None,
        status_queue: EventQueue | None = None,
        settings: Settings | None = None,
    ) -> ETLOrchestrator:
        """Assemble an ETLOrchestrator with all required dependencies wired."""
        cfg = settings or self.create_settings(config_path)
        rules = self.create_rules(rules_path)
        active_queue: EventQueue = status_queue or cast(EventQueue, _NullEventQueue())
        return ETLOrchestrator(cfg, active_queue, rules)

    def create_operator_inspector(self) -> OperatorInspector:
        """Instantiate a LocalOperatorInspector for diagnostic and read-only inspection."""
        return LocalOperatorInspector(preferences_manager=self._prefs)

    def create_operator_service(
        self,
        config_path: str | None = None,
        rules_path: str | None = None,
        inspector: OperatorInspector | None = None,
    ) -> OperatorService:
        """Assemble an OperatorService wired with an OperatorInspector."""
        active_inspector = inspector or self.create_operator_inspector()
        return OperatorService(
            inspector=active_inspector,
            config_path=config_path,
            rules_path=rules_path,
        )

    def create_studio_controller(self) -> StudioProcessController:
        """Instantiate a StudioProcessService for managing Analytics Studio."""
        return StudioProcessService()

    def create_studio_service(
        self,
        controller: StudioProcessController | None = None,
    ) -> StudioLifecycleService:
        """Assemble a StudioLifecycleService wired with a StudioProcessController."""
        active_controller = controller or self.create_studio_controller()
        return StudioLifecycleService(controller=active_controller)

    def create_vault_sync_service(
        self,
        config_path: str | None = None,
        status_queue: EventQueue | None = None,
        settings: Settings | None = None,
    ) -> VaultSyncService:
        """Assemble a VaultSyncService wired with Settings and observability."""
        cfg = settings or self.create_settings(config_path)
        active_queue: EventQueue = status_queue or cast(EventQueue, _NullEventQueue())
        return VaultSyncService(cfg, status_queue=active_queue)

    def create_engine(self) -> PersonalFinanceEngine:
        """Assemble a PersonalFinanceEngine application façade bound to this container."""
        return PersonalFinanceEngine(container=self)


# Register default container factory on PersonalFinanceEngine
PersonalFinanceEngine.set_default_container_factory(ServiceContainer)
