"""Select local Ansible consumers; use full validation when scope is ambiguous."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import yaml


def staged_paths(root: Path) -> set[Path]:
    # Disable rename detection so removals retain their old dependency scope.
    result = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--no-renames", "-z"],  # noqa: S607 -- Trusted host PATH.
        cwd=root,
        capture_output=True,
        check=True,
        timeout=15,
    )
    return {Path(os.fsdecode(name)) for name in result.stdout.split(b"\0") if name}


def role_references(value) -> set[str]:
    references = set()
    if isinstance(value, list):
        for item in value:
            references.update(role_references(item))
    elif isinstance(value, dict):
        for key, item in value.items():
            if key in {"roles", "dependencies"}:
                for role in item or []:
                    references.add(role if isinstance(role, str) else role["role"])
            elif key in {"include_role", "import_role", "ansible.builtin.include_role", "ansible.builtin.import_role"}:
                references.add(item["name"])
            elif key in {"import_playbook", "ansible.builtin.import_playbook"}:
                raise ValueError("Playbook imports need full Ansible validation")
            references.update(role_references(item))
    return references


def ansible_targets(root: Path, changed: set[Path]) -> list[Path] | None:
    """Return lint paths, [] for no Ansible change, or None for a full check."""
    shared_dirs = {"collections", "files", "scripts", "plugins", "group_vars", "host_vars", "templates", "tools"}
    shared_files = {"ansible.cfg", ".ansible-lint"}
    for path in changed:
        if path.is_absolute() or ".." in path.parts or not path.parts:
            raise ValueError(f"Expected a repository-relative changed path: {path}")
        if (
            path.parts[0] in shared_dirs
            or path.name in shared_files
            or path.name.startswith(("inventory", "requirements"))
        ):
            return None
    infrastructure = {path for path in changed if path.parts[0] in {"roles", "playbooks"}}
    if not infrastructure:
        return []
    # Deleted files can remove a dependency edge that no longer appears below.
    if any(not (root / path).is_file() for path in infrastructure):
        return None
    roles = {path.name: path for path in (root / "roles").iterdir() if path.is_dir()}
    playbooks = sorted((root / "playbooks").glob("*.yml"))
    try:
        dependencies = {
            name: set().union(
                *(
                    role_references(yaml.safe_load(path.read_text()))
                    for section in ("tasks", "meta", "handlers")
                    for path in (role / section).rglob("*")
                    if path.suffix in {".yml", ".yaml"} and path.is_file()
                )
            )
            for name, role in roles.items()
        }
        consumers = {path: role_references(yaml.safe_load(path.read_text())) for path in playbooks}
        if any(not refs <= roles.keys() for refs in [*dependencies.values(), *consumers.values()]):
            return None  # Templated or external role names cannot be resolved locally.
    except (KeyError, TypeError, ValueError, yaml.YAMLError):
        return None
    affected = {path.parts[1] for path in infrastructure if path.parts[0] == "roles"}
    if not affected <= roles.keys():
        return None
    while True:
        expanded = affected | {name for name, refs in dependencies.items() if refs & affected}
        if expanded == affected:
            break
        affected = expanded
    selected_plays = {path for path, refs in consumers.items() if refs & affected or path.relative_to(root) in changed}
    selected_roles = affected | set().union(*(consumers[path] for path in selected_plays))
    while True:
        expanded = selected_roles | set().union(*(dependencies[name] for name in selected_roles))
        if expanded == selected_roles:
            break
        selected_roles = expanded
    # Unsupported layouts must not silently omit a changed playbook or role.
    if any(path.parts[0] == "playbooks" and root / path not in consumers for path in infrastructure):
        return None
    return sorted(
        [*(Path("roles") / name for name in selected_roles), *(path.relative_to(root) for path in selected_plays)]
    )
