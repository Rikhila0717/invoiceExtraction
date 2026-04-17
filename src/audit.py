"""
Audit trail — append-only log for every pipeline step.

Each entry captures: what was done, what was found, what was assumed,
and confidence levels.  The trail is the backbone of the explainability
requirement: auditors can reconstruct exactly why a decision was made.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from src.models import AuditEntry

logger = logging.getLogger(__name__)


class AuditTrail:
    """In-memory audit log that can be serialized to JSON for persistence."""

    def __init__(self) -> None:
        self.entries: list[AuditEntry] = []

    def log(
        self,
        step: str,
        action: str,
        details: dict | None = None,
        confidence: float | None = None,
    ) -> AuditEntry:
        entry = AuditEntry(
            timestamp=datetime.now(timezone.utc).isoformat(),
            step=step,
            action=action,
            details=details or {},
            confidence=confidence,
        )
        self.entries.append(entry)
        logger.info("[AUDIT] %s | %s | %s", step, action, details)
        return entry

    def to_list(self) -> list[AuditEntry]:
        return list(self.entries)

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(
            [e.model_dump() for e in self.entries], indent=indent
        )

    def save(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.to_json())
        logger.info("Audit trail saved to %s", path)
