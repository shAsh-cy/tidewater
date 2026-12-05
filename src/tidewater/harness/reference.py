"""The reference engine as a harness engine factory.

The harness hands every engine the same collaborators; this module builds
``tidewater.engine`` from them. Options of a run go through
``EngineConfig.from_options``, so the harness uses the engine's option names.
"""

from __future__ import annotations

from tidewater.core.protocols import MaintenanceEngine
from tidewater.engine.config import EngineConfig
from tidewater.engine.context import EngineContext
from tidewater.engine.engine import TidewaterEngine
from tidewater.harness.world import EngineHandles

REFERENCE_SPEC = "tidewater.harness.reference:reference_engine"


def reference_engine(handles: EngineHandles) -> MaintenanceEngine:
    """Tidewater's own engine over the world's catalog, store, clock, ids and meter."""
    context = EngineContext(
        catalog=handles.catalog,
        store=handles.store,
        clock=handles.clock,
        ids=handles.ids,
        meter=handles.meter,
        config=EngineConfig(),
    )
    return TidewaterEngine(context)
