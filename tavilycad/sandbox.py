"""Run LLM-generated CadQuery scripts with defense-in-depth restrictions.

Layers: (1) static AST validation, (2) restricted builtins and import hook inside
the runner, (3) a separate process with a scrubbed environment, a temp working
directory, a wall-clock timeout and (on POSIX) CPU and file-size limits.

This is NOT a hard security boundary. A determined attacker could find a way
around Python-level restrictions. For stronger isolation run the app in a VM
or container.
"""
import ast
import json
import os
import signal
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ALLOWED_IMPORTS = {"cadquery", "math", "itertools", "functools", "typing", "collections", "enum", "dataclasses"}

BLOCKED_NAMES = {
    "open", "exec", "eval", "compile", "__import__", "input", "breakpoint",
    "globals", "locals", "vars", "getattr", "setattr", "delattr", "memoryview",
    "exit", "quit", "help",
}

BLOCKED_ATTRS = {
    "importers", "exporters", "importStep", "importDXF", "importBrep", "importSVG",
    "export", "exportStl", "exportStep", "os", "sys", "subprocess", "socket",
    "builtins", "importlib", "ctypes", "shutil", "pathlib", "io", "system",
    "popen", "environ", "read_text", "write_text", "read_bytes", "write_bytes",
}

MAX_SCRIPT_CHARS = 20_000


class ScriptRejected(ValueError):
    pass


def validate_script(script: str) -> None:
    if len(script) > MAX_SCRIPT_CHARS:
        raise ScriptRejected("Script is too long.")
    try:
        tree = ast.parse(script)
    except SyntaxError as e:
        raise ScriptRejected(f"Syntax error on line {e.lineno}: {e.msg}") from e

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] not in ALLOWED_IMPORTS:
                    raise ScriptRejected(f"Import of '{alias.name}' is not allowed.")
        elif isinstance(node, ast.ImportFrom):
            if node.level or (node.module or "").split(".")[0] not in ALLOWED_IMPORTS:
                raise ScriptRejected(f"Import from '{node.module}' is not allowed.")
        elif isinstance(node, ast.Name):
            if node.id in BLOCKED_NAMES or (node.id.startswith("__") and node.id.endswith("__")):
                raise ScriptRejected(f"Use of '{node.id}' is not allowed.")
        elif isinstance(node, ast.Attribute):
            if node.attr in BLOCKED_ATTRS or node.attr.startswith("__"):
                raise ScriptRejected(f"Access to attribute '{node.attr}' is not allowed.")


@dataclass
class RunResult:
    ok: bool
    error: str | None = None
    stl_path: Path | None = None
    step_path: Path | None = None


def _limits(timeout_s: int):
    def apply():
        os.setsid()
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (timeout_s + 5, timeout_s + 5))
        resource.setrlimit(resource.RLIMIT_FSIZE, (300 * 1024 * 1024, 300 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    return apply


def run_script(script: str, out_dir: Path, name: str = "model", timeout_s: int = 60, data: dict | None = None) -> RunResult:
    """Validate and execute `script`; on success write `<name>.stl` and `<name>.step` into out_dir.

    `data` (JSON-serialisable) is exposed to the script as the read-only-by-convention variable `DATA`."""
    try:
        validate_script(script)
    except ScriptRejected as e:
        return RunResult(ok=False, error=f"Script rejected: {e}")

    out_dir.mkdir(parents=True, exist_ok=True)
    runner = Path(__file__).with_name("sandbox_runner.py")
    with tempfile.TemporaryDirectory(prefix="tavilycad-run-") as tmp:
        tmp_path = Path(tmp)
        (tmp_path / "script.py").write_text(script)
        if data is not None:
            (tmp_path / "data.json").write_text(json.dumps(data))
        env = {"PATH": os.environ.get("PATH", ""), "PYTHONHASHSEED": "0"}
        if sys.platform == "win32":
            env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", "")
        kwargs: dict = {}
        if os.name == "posix":
            kwargs["preexec_fn"] = _limits(timeout_s)
        proc = subprocess.Popen(
            [sys.executable, str(runner), "script.py", name],
            cwd=tmp_path,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            **kwargs,
        )
        try:
            _, stderr = proc.communicate(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            if os.name == "posix":
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
            proc.communicate()
            return RunResult(ok=False, error=f"Script timed out after {timeout_s} seconds.")

        status_file = tmp_path / "status.json"
        if not status_file.exists():
            return RunResult(ok=False, error=f"Script crashed.\n{(stderr or '')[-1500:]}")
        status = json.loads(status_file.read_text())
        if not status["ok"]:
            return RunResult(ok=False, error=status["error"][-2000:])

        stl = out_dir / f"{name}.stl"
        step = out_dir / f"{name}.step"
        (tmp_path / f"{name}.stl").replace(stl)
        (tmp_path / f"{name}.step").replace(step)
        return RunResult(ok=True, stl_path=stl, step_path=step)
