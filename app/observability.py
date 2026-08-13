"""Portable trace recorder with optional Langfuse export."""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class Span:
    name: str
    started_at: float = field(default_factory=time.perf_counter)
    metadata: dict[str, Any] = field(default_factory=dict)


class TraceRecorder:
    """Capture an auditable agent/tool chain locally and in Langfuse when configured."""

    def __init__(self, trace_dir: Path) -> None:
        self.trace_dir = trace_dir
        self.trace_dir.mkdir(parents=True, exist_ok=True)
        self.events: list[dict[str, Any]] = []

    @contextmanager
    def span(self, name: str, **metadata: Any) -> Iterator[Span]:
        span = Span(name=name, metadata=metadata)
        try:
            yield span
            status = "ok"
        except Exception as exc:
            status = "error"
            span.metadata["error"] = str(exc)
            raise
        finally:
            self.events.append({
                "name": name,
                "status": status,
                "duration_ms": round((time.perf_counter() - span.started_at) * 1000, 2),
                "metadata": span.metadata,
            })

    def flush(self, session_id: str) -> None:
        target = self.trace_dir / f"{session_id}.json"
        target.write_text(json.dumps(self.events, indent=2), encoding="utf-8")
        if os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"):
            self._export_langfuse(session_id)

    def event(self, name: str, *, status: str = "ok", **metadata: Any) -> None:
        """Record an instantaneous decision or completed tool call."""
        self.events.append({
            "name": name,
            "status": status,
            "duration_ms": 0.0,
            "metadata": metadata,
        })

    def _export_langfuse(self, session_id: str) -> None:
        try:
            from langfuse import Langfuse

            client = Langfuse()
            trace = client.start_span(name="incident_swarm")
            trace.update_trace(name="incident_swarm", session_id=session_id)
            for event in self.events:
                trace.start_observation(
                    name=event["name"],
                    as_type=("tool" if event["name"].startswith("tool.") else "agent"),
                    metadata=event,
                ).end()
            trace.end()
            client.flush()
        except Exception as exc:  # noqa: BLE001 - telemetry must never break incident handling
            logger.warning("Langfuse export failed: %s", exc)
