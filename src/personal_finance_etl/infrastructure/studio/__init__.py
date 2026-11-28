"""Infrastructure adapters for PFETL Analytics Studio process orchestration.

Owns
----
- Executable resolution across packaged, global CLI, installed package, and dev layouts.
- Subprocess lifecycle supervision, `/healthz` readiness polling, and bounded log capture.

Does not own
-------------
- Studio analytical logic, NiceGUI pages, or DuckDB/SQLite connections.
- UI widgets or Tkinter event loops (owned by presentation.desktop).
"""

from personal_finance_etl.infrastructure.studio.process_service import StudioProcessService
from personal_finance_etl.infrastructure.studio.resolver import (
    StudioCommand,
    resolve_studio_executable,
)

__all__ = [
    "StudioCommand",
    "StudioProcessService",
    "resolve_studio_executable",
]
