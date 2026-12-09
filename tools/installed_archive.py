"""Prove the Common an environment imports is the installed release archive.

Run with ``python -I`` from the environment under test. The copy must sit inside that
environment and name the expected release, so neither a copy bundled in the shared image
nor the checkout's source tree can satisfy the check.
"""
import sys
from pathlib import Path


def require_inside(module_file, prefix):
    """Return the module path, or refuse one that is not inside the environment prefix."""
    module = Path(module_file).resolve()
    environment = Path(prefix).resolve()
    if not module.is_relative_to(environment):
        raise SystemExit(f"{module} is not inside the environment {environment}")
    return module


def check(version):
    import importlib.metadata as metadata

    import livingproof_common
    from livingproof_common.versioning import Consumer, current_version, display

    installed = metadata.version("livingproof-common")
    if installed != version:
        raise SystemExit(f"installed {installed}, expected {version}")
    shown = display(
        {"base_version": version, "history": "tagged", "state": "clean", "distance": 0}
    )
    assert shown == version, shown
    module = require_inside(livingproof_common.__file__, sys.prefix)
    assert not metadata.distribution("livingproof-common").entry_points
    _, recorded_version, source = current_version(Consumer("livingproof-common", module.parent))
    assert (recorded_version, source) == (version, "recorded-build"), (recorded_version, source)
    print(f"installed livingproof-common {installed} from {module}")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "check":
        raise SystemExit("usage: installed_archive.py check VERSION")
    check(sys.argv[2])
