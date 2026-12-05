"""Changed-source selection preserves consumers and full validation fallbacks."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml


@pytest.fixture
def selector(load_module):
    return load_module("tools/commit_checks.py")


@pytest.fixture
def tree(tmp_path):
    def write(path, content):
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)

    write("roles/base/tasks/main.yml", "[]\n")
    write("roles/base/tasks/dynamic.yml", "[]\n")
    write("roles/consumer/meta/main.yml", "dependencies: [base]\n")
    write("roles/consumer/tasks/main.yml", "[]\n")
    write("roles/outer/tasks/main.yml", "- ansible.builtin.include_role: {name: consumer}\n")
    write("roles/unrelated/tasks/main.yml", "[]\n")
    for name in ("consumer", "outer", "unrelated"):
        write(f"playbooks/{name}.yml", f"- hosts: all\n  roles: [{name}]\n")
    return tmp_path


def test_role_change_selects_transitive_consumers_and_entry_points(selector, tree):
    assert selector.ansible_targets(tree, {Path("roles/base/tasks/dynamic.yml")}) == [
        Path("playbooks/consumer.yml"),
        Path("playbooks/outer.yml"),
        Path("roles/base"),
        Path("roles/consumer"),
        Path("roles/outer"),
    ]


def test_playbook_change_includes_dependencies_without_unrelated_consumers(selector, tree):
    assert selector.ansible_targets(tree, {Path("playbooks/consumer.yml")}) == [
        Path("playbooks/consumer.yml"),
        Path("roles/base"),
        Path("roles/consumer"),
    ]


@pytest.mark.parametrize("path", ["README.md", "docs/example.md", "tests/test_example.py", "pyproject.toml"])
def test_non_ansible_changes_skip_ansible(selector, tree, path):
    assert selector.ansible_targets(tree, {Path(path)}) == []


@pytest.mark.parametrize(
    "path",
    [
        "inventory.example.yml",
        "ansible.cfg",
        ".ansible-lint",
        "collections/requirements.yml",
        "plugins/action/example.py",
        "scripts/example.py",
        "files/example.j2",
        "group_vars/all.yml",
        "requirements.txt",
        "tools/commit_checks.py",
        "roles/base/tasks/deleted.yml",
        "playbooks/deleted.yml",
    ],
)
def test_shared_or_deleted_sources_require_full_ansible(selector, tree, path):
    assert selector.ansible_targets(tree, {Path(path)}) is None


@pytest.mark.parametrize(
    "content",
    [
        "- ansible.builtin.include_role: {name: '{{ selected_role }}'}\n",
        "- ansible.builtin.import_role: {name: missing}\n",
    ],
)
def test_unresolved_role_edges_require_full_ansible(selector, tree, content):
    (tree / "roles/outer/tasks/main.yml").write_text(content)
    assert selector.ansible_targets(tree, {Path("roles/base/tasks/main.yml")}) is None


def test_playbook_import_requires_full_ansible(selector, tree):
    (tree / "playbooks/outer.yml").write_text("- ansible.builtin.import_playbook: consumer.yml\n")
    assert selector.ansible_targets(tree, {Path("playbooks/consumer.yml")}) is None


def test_dependency_cycles_terminate(selector, tree):
    (tree / "roles/base/tasks/main.yml").write_text("- include_role: {name: outer}\n")
    targets = selector.ansible_targets(tree, {Path("roles/base/tasks/main.yml")})
    assert Path("roles/outer") in targets and Path("roles/unrelated") not in targets


def test_yaml_extension_role_edges_are_included(selector, tree):
    (tree / "roles/unrelated/tasks/extra.yaml").write_text("- import_role: {name: base}\n")
    targets = selector.ansible_targets(tree, {Path("roles/base/tasks/main.yml")})
    assert Path("roles/unrelated") in targets and Path("playbooks/unrelated.yml") in targets


def test_file_outside_named_roles_falls_back(selector, tree):
    (tree / "roles/README.md").write_text("Role notes\n")
    assert selector.ansible_targets(tree, {Path("roles/README.md")}) is None


def test_staged_paths_preserve_deleted_names_and_whitespace(selector, tree, monkeypatch):
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        return SimpleNamespace(stdout=b"roles/old/tasks/main.yml\0roles/new/tasks/main.yml\0docs/a b.md\0")

    monkeypatch.setattr(selector.subprocess, "run", run)
    assert selector.staged_paths(tree) == {
        Path("roles/old/tasks/main.yml"),
        Path("roles/new/tasks/main.yml"),
        Path("docs/a b.md"),
    }
    assert "--cached" in calls[0] and "--no-renames" in calls[0] and "-z" in calls[0]


@pytest.fixture
def runner(load_module, selector, monkeypatch):
    monkeypatch.setitem(sys.modules, "commit_checks", selector)
    monkeypatch.setitem(sys.modules, "repository_checks", load_module("tools/repository_checks.py"))
    return load_module("tools/validate.py")


def test_targeted_syntax_check_includes_dynamic_role_tasks(runner, tree, tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "ROOT", tree)
    monkeypatch.setattr(runner, "binary", lambda name: name)
    commands = []
    monkeypatch.setattr(runner, "command", lambda argv, env: commands.append(argv))
    runner.ansible_checks({}, tmp_path, [Path("roles/base")])
    harness = yaml.safe_load((tmp_path / "all-role-tasks.yml").read_text())
    assert {task["ansible.builtin.import_role"]["tasks_from"] for task in harness[0]["tasks"]} == {"main", "dynamic"}
    assert commands[0] == ["ansible-lint", "--offline", "roles/base"]
    assert commands[1][1] == "--syntax-check"


@pytest.mark.parametrize("commit", [False, True])
def test_commit_mode_skips_only_integration_and_coverage_full_mode_keeps_both(
    runner,
    selector,
    tmp_path,
    monkeypatch,
    commit,
):
    monkeypatch.setattr(sys, "argv", ["validate.py", "--commit", "--", "README.md"] if commit else ["validate.py"])
    monkeypatch.setattr(runner, "CHECKS", ["ansible", "tests"])
    monkeypatch.setattr(runner, "check_repository", lambda: [])
    monkeypatch.setattr(runner, "source_files", lambda: [])
    monkeypatch.setattr(runner, "validation_environment", lambda directory: {})
    monkeypatch.setattr(selector, "staged_paths", lambda root: {Path("roles/old/tasks/deleted.yml")})
    scopes = []
    monkeypatch.setattr(runner, "ansible_checks", lambda env, directory, targets=None: scopes.append(targets))
    commands = []
    reports = []

    def command(argv, env):
        commands.append(argv)
        for arg in argv:
            if arg.startswith("--cov-report=json:"):
                Path(arg.removeprefix("--cov-report=json:")).write_text(json.dumps({"files": {}}))

    monkeypatch.setattr(runner, "command", command)
    monkeypatch.setattr(runner, "coverage_checks", lambda report, files: reports.append(report))
    assert runner.main() == 0
    assert scopes == [None]  # Staged deletions still force a full Ansible check even with supplied filenames.
    if commit:
        assert commands == [[sys.executable, "-m", "pytest", "-m", "not ansible_integration", "--no-cov"]]
        assert reports == []
    else:
        assert "--cov" in commands[0] and "not ansible_integration" not in commands[0]
        assert reports == [{"files": {}}]
