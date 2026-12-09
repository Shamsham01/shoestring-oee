"""Synchronous projection registry.

A projector turns events into current-state tables (job state, downtime
intervals, quality totals). Projectors run inside the same database transaction
as the event insert, so state and history can never disagree: if a projector
fails, the event is rolled back too.

Projections hold no information that is not in the event store, so they can be
rebuilt at any time with ``manage.py rebuild_projections``. The jobs projector
folds command-service events. Engine events without its actor marker are
reported as incompatible and are not counted as reconstructed; the command
exits non-zero when any remain. It does not invent session data for them.
"""

from __future__ import annotations

from typing import Protocol


class Projector(Protocol):
    name: str

    def reset(self) -> None:
        """Delete all rows this projector owns."""

    def apply(self, event) -> None:
        """Update projection rows for one newly stored event."""


_registry: list[Projector] = []


def register(projector: Projector) -> Projector:
    if any(p.name == projector.name for p in _registry):
        raise ValueError(f"Projector {projector.name!r} is already registered")
    _registry.append(projector)
    return projector


def unregister(name: str) -> None:
    _registry[:] = [p for p in _registry if p.name != name]


def registered() -> list[Projector]:
    return list(_registry)
