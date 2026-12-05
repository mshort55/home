"""Every retained verification feature must invoke a supported validation CLI."""

import runpy
import sys
from pathlib import Path


def test_driver_features_are_accepted_by_validation_cli(load_module, monkeypatch):
    checks = load_module("tools/repository_checks.py")
    monkeypatch.setitem(sys.modules, "repository_checks", checks)
    runner = load_module("tools/validate.py")
    # Stop after argument parsing, before any source scan or external process.
    monkeypatch.setattr(runner, "check_repository", lambda: ["Argument parsing completed"])
    driver = runpy.run_path(
        str(Path(__file__).resolve().parents[1] / ".agent/skills/verify-home-validation/scripts/drive")
    )
    for arguments in driver["FEATURES"].values():
        monkeypatch.setattr(sys, "argv", ["validate.py", *arguments])
        assert runner.main() == 1
