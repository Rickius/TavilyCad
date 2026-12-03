"""Runs inside the sandbox subprocess. Not imported by the app."""
import builtins
import json
import os
import socket
import sys
import traceback

ALLOWED = {"cadquery", "math", "itertools", "functools", "typing", "collections", "enum", "dataclasses"}
_real_import = builtins.__import__


def _guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
    if level or name.split(".")[0] not in ALLOWED:
        raise ImportError(f"Import of '{name}' is not allowed.")
    return _real_import(name, globals, locals, fromlist, level)


SAFE_BUILTINS = {
    n: getattr(builtins, n)
    for n in (
        "abs all any bool dict divmod enumerate filter float int isinstance len list map max min "
        "pow print range reversed round set slice sorted str sum tuple zip True False None "
        "Exception ValueError TypeError ArithmeticError ZeroDivisionError IndexError KeyError "
        "StopIteration AssertionError range object property staticmethod classmethod super type "
        "issubclass hasattr callable"
    ).split()
}
SAFE_BUILTINS["__import__"] = _guarded_import
SAFE_BUILTINS["__build_class__"] = builtins.__build_class__


def _write(ok, error=None):
    with open("status.json", "w") as f:
        json.dump({"ok": ok, "error": error}, f)


def main(script_file: str, name: str) -> None:
    source = open(script_file).read()

    # Load CadQuery before locking anything down.
    import cadquery as cq

    def no_network(*a, **k):
        raise OSError("Network access is not allowed.")

    socket.socket = no_network  # type: ignore[assignment]
    socket.create_connection = no_network  # type: ignore[assignment]

    namespace = {"__builtins__": SAFE_BUILTINS, "__name__": "__sandbox__"}
    if os.path.exists("data.json"):
        with open("data.json") as f:
            namespace["DATA"] = json.load(f)
    try:
        exec(compile(source, "script.py", "exec"), namespace)
        result = namespace.get("result")
        if result is None:
            raise ValueError("The script must define a variable named `result` holding the final CadQuery object.")
        if isinstance(result, cq.Workplane):
            shape = result.findSolid()
        elif isinstance(result, cq.Assembly):
            shape = result.toCompound()
        else:
            shape = result
        if hasattr(shape, "Volume") and shape.Volume() <= 0:
            raise ValueError("The resulting solid has zero volume.")
        cq.exporters.export(result, f"{name}.stl", tolerance=0.05, angularTolerance=0.1)
        cq.exporters.export(result, f"{name}.step")
        _write(True)
    except BaseException:
        _write(False, traceback.format_exc())


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
