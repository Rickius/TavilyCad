import json
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .config import DATA_DIR
from .events import EventLog
from .logo_project import DATA_NOTE
from .params import Param, extract_params


@dataclass
class Version:
    number: int
    script: str
    instruction: str
    created: str
    stl_path: Path
    step_path: Path
    report: dict

    def summary(self) -> dict:
        return {"version": self.number, "instruction": self.instruction, "timestamp": self.created, "report": self.report}


@dataclass
class Project:
    id: str
    height_mm: float
    prompt: str
    mime: str
    directory: Path
    reference: bytes | None = None
    description: dict = field(default_factory=dict)
    versions: list[Version] = field(default_factory=list)
    current: int = -1  # index into versions
    counter: int = 0
    kind: str = "image"  # image | logo
    source_url: str | None = None
    data: dict | None = None  # host-injected DATA for the sandbox (logo shapes)
    events: EventLog = field(default_factory=EventLog)

    @property
    def data_note(self) -> str:
        return DATA_NOTE if self.data else ""

    @property
    def current_version(self) -> Version | None:
        return self.versions[self.current] if 0 <= self.current < len(self.versions) else None

    def next_dir(self) -> tuple[int, Path]:
        number = self.counter + 1
        return number, self.directory / f"v{number}"

    def add_version(self, script: str, instruction: str, stl: Path, step: Path, report: dict) -> Version:
        # A new edit after an undo discards the redo branch. Version numbers are never reused.
        self.versions = self.versions[: self.current + 1]
        self.counter += 1
        number = self.counter
        v = Version(number, script, instruction, datetime.now(timezone.utc).isoformat(), stl, step, report)
        self.versions.append(v)
        self.current = len(self.versions) - 1
        return v

    def undo(self) -> bool:
        if self.current > 0:
            self.current -= 1
            return True
        return False

    def redo(self) -> bool:
        if self.current < len(self.versions) - 1:
            self.current += 1
            return True
        return False

    def state(self) -> dict:
        cur = self.current_version
        params: list[Param] = extract_params(cur.script) if cur else []
        return {
            "id": self.id,
            "kind": self.kind,
            "source_url": self.source_url,
            "events": self.events.snapshot(),
            "height_mm": self.height_mm,
            "prompt": self.prompt,
            "description": self.description,
            "current_version": cur.number if cur else None,
            "can_undo": self.current > 0,
            "can_redo": 0 <= self.current < len(self.versions) - 1,
            "versions": [v.summary() for v in self.versions],
            "parameters": [p.model_dump() for p in params],
            "report": cur.report if cur else None,
            "script": cur.script if cur else None,
        }


class ProjectStore:
    def __init__(self, root: Path | None = None):
        self.root = (root or DATA_DIR) / "projects"
        self._projects: dict[str, Project] = {}
        self._lock = threading.Lock()

    def create(self, height_mm: float, prompt: str, image: bytes | None, mime: str, kind: str = "image", source_url: str | None = None) -> Project:
        pid = uuid.uuid4().hex[:12]
        directory = self.root / pid
        directory.mkdir(parents=True, exist_ok=True)
        if image:
            (directory / "reference").write_bytes(image)
        (directory / "project.json").write_text(json.dumps({"height_mm": height_mm, "prompt": prompt}))
        project = Project(pid, height_mm, prompt, mime, directory, reference=image, kind=kind, source_url=source_url)
        with self._lock:
            self._projects[pid] = project
        return project

    def get(self, pid: str) -> Project | None:
        return self._projects.get(pid)
