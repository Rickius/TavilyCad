import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from .events import EventLog


class Cancelled(Exception):
    pass


@dataclass
class Job:
    id: str
    project_id: str
    status: str = "queued"  # queued | running | done | failed | cancelled
    stage: str = "queued"
    round: int = 0
    total_rounds: int = 0
    message: str = ""
    error: str | None = None
    result: Any = None
    events: EventLog = field(default_factory=EventLog)

    def to_dict(self) -> dict:
        return {
            "id": self.id, "project_id": self.project_id, "status": self.status, "stage": self.stage,
            "round": self.round, "total_rounds": self.total_rounds, "message": self.message,
            "error": self.error, "result": self.result, "events": self.events.snapshot(),
        }


class JobHandle:
    """Passed to job functions to report progress, record events and honour cancellation."""

    def __init__(self, job: Job, cancel_event: threading.Event):
        self.job = job
        self._cancel = cancel_event

    @property
    def events(self) -> EventLog:
        return self.job.events

    def set_result(self, result) -> None:
        """Publish a partial result while the job is still running."""
        self.job.result = result

    def check_cancelled(self) -> None:
        if self._cancel.is_set():
            raise Cancelled()

    def update(self, stage: str, message: str = "", round: int = 0, total_rounds: int = 0) -> None:
        self.check_cancelled()
        self.job.stage, self.job.message = stage, message
        self.job.round, self.job.total_rounds = round, total_rounds

    @contextmanager
    def span(self, actor: str, action: str, detail: str = "", **meta):
        self.check_cancelled()
        with self.events.span(actor, action, detail, **meta) as ev:
            yield ev


class JobStore:
    def __init__(self):
        self._jobs: dict[str, tuple[Job, threading.Event]] = {}

    def start(self, project_id: str, fn, events: EventLog | None = None) -> Job:
        job = Job(id=uuid.uuid4().hex[:12], project_id=project_id)
        if events is not None:
            job.events = events
        cancel = threading.Event()
        self._jobs[job.id] = (job, cancel)
        handle = JobHandle(job, cancel)

        def run():
            job.status = "running"
            try:
                job.result = fn(handle)
                job.status, job.stage = "done", "done"
            except Cancelled:
                job.status, job.stage = "cancelled", "cancelled"
            except Exception as e:  # surfaced to the UI as a readable error
                job.status, job.stage, job.error = "failed", "failed", str(e)

        threading.Thread(target=run, daemon=True).start()
        return job

    def get(self, job_id: str) -> Job | None:
        entry = self._jobs.get(job_id)
        return entry[0] if entry else None

    def cancel(self, job_id: str) -> bool:
        entry = self._jobs.get(job_id)
        if not entry:
            return False
        entry[1].set()
        return True
