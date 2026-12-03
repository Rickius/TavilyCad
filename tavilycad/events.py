"""Activity events: who did what, for how long, with what result. Shown live in the UI."""
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field

ACTORS = ("tavily", "token_factory", "local")


@dataclass
class Event:
    id: int
    ts: float
    actor: str  # tavily | token_factory | local
    action: str
    detail: str = ""
    status: str = "running"  # running | done | error | cancelled
    duration_ms: int | None = None
    meta: dict = field(default_factory=dict)
    _started: float = field(default=0.0, repr=False)

    def to_dict(self) -> dict:
        return {
            "id": self.id, "ts": self.ts, "actor": self.actor, "action": self.action, "detail": self.detail,
            "status": self.status, "duration_ms": self.duration_ms, "meta": dict(self.meta),
        }


class EventLog:
    def __init__(self) -> None:
        self._events: list[Event] = []
        self._lock = threading.Lock()

    def start(self, actor: str, action: str, detail: str = "", **meta) -> Event:
        assert actor in ACTORS, actor
        with self._lock:
            ev = Event(len(self._events) + 1, time.time(), actor, action, detail, meta=meta)
            ev._started = time.monotonic()
            self._events.append(ev)
            return ev

    def finish(self, ev: Event, status: str = "done") -> None:
        with self._lock:
            ev.status = status
            ev.duration_ms = int((time.monotonic() - ev._started) * 1000)

    def add(self, actor: str, action: str, detail: str = "", status: str = "done", **meta) -> Event:
        ev = self.start(actor, action, detail, **meta)
        self.finish(ev, status)
        ev.duration_ms = 0
        return ev

    @contextmanager
    def span(self, actor: str, action: str, detail: str = "", **meta):
        ev = self.start(actor, action, detail, **meta)
        try:
            yield ev
        except BaseException as e:
            if type(e).__name__ == "Cancelled":
                self.finish(ev, "cancelled")
            else:
                if not ev.detail or ev.detail == detail:
                    ev.detail = (str(e).strip().splitlines() or [type(e).__name__])[-1][:300]
                self.finish(ev, "error")
            raise
        else:
            self.finish(ev, "done")

    def snapshot(self) -> list[dict]:
        with self._lock:
            return [e.to_dict() for e in self._events]
