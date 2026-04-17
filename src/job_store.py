"""
File-based job store for tracking invoice processing jobs.

Each job is a JSON file in the jobs/ directory. No external database
required — keeps the system lightweight and easy to inspect/debug.

Job lifecycle:
  pending_confirmation → processing → complete | failed | invalid
                       → cancelled  (on timeout or user cancel)
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, Field

from src.config import OUTPUT_DIR

logger = logging.getLogger(__name__)

JOBS_DIR = OUTPUT_DIR / "jobs"


class JobStatus(str, Enum):
    PENDING_CONFIRMATION = "pending_confirmation"
    PROCESSING = "processing"
    COMPLETE = "complete"
    FAILED = "failed"
    INVALID = "invalid"
    CANCELLED = "cancelled"


class Job(BaseModel):
    job_id: str
    status: JobStatus = JobStatus.PENDING_CONFIRMATION
    user_email: str
    filename: str
    file_path: str
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
    )
    updated_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
    )
    result: Optional[dict[str, Any]] = None
    error: Optional[str] = None


class JobStore:
    """Persist and retrieve jobs as individual JSON files."""

    def __init__(self, jobs_dir: Path | None = None) -> None:
        self.jobs_dir = jobs_dir or JOBS_DIR
        self.jobs_dir.mkdir(parents=True, exist_ok=True)

    def _path(self, job_id: str) -> Path:
        return self.jobs_dir / f"{job_id}.json"

    def create(self, user_email: str, filename: str, file_path: str) -> Job:
        job = Job(
            job_id=uuid.uuid4().hex[:12],
            user_email=user_email,
            filename=filename,
            file_path=file_path,
        )
        self._save(job)
        logger.info("Created job %s for %s", job.job_id, filename)
        return job

    def get(self, job_id: str) -> Job | None:
        path = self._path(job_id)
        if not path.exists():
            return None
        return Job.model_validate_json(path.read_text())

    def update_status(
        self,
        job_id: str,
        status: JobStatus,
        *,
        result: dict | None = None,
        error: str | None = None,
    ) -> Job | None:
        job = self.get(job_id)
        if not job:
            return None
        job.status = status
        job.updated_at = datetime.now(timezone.utc).isoformat()
        if result is not None:
            job.result = result
        if error is not None:
            job.error = error
        self._save(job)
        logger.info("Job %s → %s", job_id, status.value)
        return job

    def list_jobs(self) -> list[Job]:
        jobs = []
        for path in sorted(self.jobs_dir.glob("*.json"), reverse=True):
            try:
                jobs.append(Job.model_validate_json(path.read_text()))
            except Exception:
                continue
        return jobs

    def _save(self, job: Job) -> None:
        self._path(job.job_id).write_text(job.model_dump_json(indent=2))
