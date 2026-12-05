"""Commit checks stay inexpensive while full validation retains its gates."""

import json
import sys
from pathlib import Path

import pytest
import yaml


@pytest.fixture
def runner(load_module, monkeypatch):
    monkeypatch.setitem(sys.modules, "repository_checks", load_module("tools/repository_checks.py"))
    return load_module("tools/validate.py")


@pytest.mark.parametrize("commit", [False, True])
def test_commit_defers_ansible_dependencies_integration_and_coverage(runner, monkeypatch, commit):
    monkeypatch.setattr(sys, "argv", ["validate.py", "--commit"] if commit else ["validate.py"])
    monkeypatch.setattr(runner, "CHECKS", ["ansible", "tests", "dependencies"])
    monkeypatch.setattr(runner, "check_repository", lambda: [])
    monkeypatch.setattr(runner, "source_files", lambda: [])
    monkeypatch.setattr(runner, "validation_environment", lambda directory: {})
    ansible_calls = []
    monkeypatch.setattr(runner, "ansible_checks", lambda env, directory: ansible_calls.append(directory))
    commands = []
    reports = []

    def command(argv, env):
        commands.append(argv)
        if argv == [sys.executable, "-m", "pip", "check"]:
            raise RuntimeError("Dependency verification reached")
        for arg in argv:
            if arg.startswith("--cov-report=json:"):
                Path(arg.removeprefix("--cov-report=json:")).write_text(json.dumps({"files": {}}))

    monkeypatch.setattr(runner, "command", command)
    monkeypatch.setattr(runner, "coverage_checks", lambda report, files: reports.append(report))
    if commit:
        assert runner.main() == 0
        assert commands == [[sys.executable, "-m", "pytest", "-m", "not ansible_integration", "--no-cov"]]
        assert not ansible_calls and not reports
    else:
        with pytest.raises(RuntimeError, match="Dependency verification reached"):
            runner.main()
        assert len(ansible_calls) == 1
        assert "--cov" in commands[0] and "not ansible_integration" not in commands[0]
        assert reports == [{"files": {}}]


@pytest.mark.parametrize("extra", [["--checks", "tests"], ["--audit"]])
def test_commit_mode_cannot_mix_with_full_validation_options(runner, monkeypatch, extra):
    monkeypatch.setattr(sys, "argv", ["validate.py", "--commit", *extra])
    with pytest.raises(SystemExit) as error:
        runner.main()
    assert error.value.code == 2


def test_full_syntax_check_imports_all_roles_and_dynamic_task_files(runner, tmp_path, monkeypatch):
    for relative in ["roles/first/tasks/main.yml", "roles/first/tasks/dynamic.yml", "roles/second/tasks/main.yml"]:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("[]\n")
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    monkeypatch.setattr(runner, "binary", lambda name: name)
    commands = []
    monkeypatch.setattr(runner, "command", lambda argv, env: commands.append(argv))
    runner.ansible_checks({}, tmp_path)
    harness = yaml.safe_load((tmp_path / "all-role-tasks.yml").read_text())
    imports = [task["ansible.builtin.import_role"] for task in harness[0]["tasks"]]
    assert {(item["name"], item["tasks_from"]) for item in imports} == {
        ("first", "main"),
        ("first", "dynamic"),
        ("second", "main"),
    }
    assert commands[0] == ["ansible-lint", "--offline", "playbooks", "roles"]
    assert commands[1][1] == "--syntax-check"
