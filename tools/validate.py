#!/usr/bin/env python3
"""Run offline validation; optionally audit online vulnerability data and Git history."""

from __future__ import annotations

import argparse
import configparser
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

import yaml
from repository_checks import HASHED_LOCKS, ROOT, check_repository, hashed_requirements, private_path, source_files

CHECKS = ["repository", "python", "yaml", "ansible", "shell", "php", "containers", "secrets", "tests", "dependencies"]


def command(arguments: list[str], env: dict[str, str], *, timeout: int = 600) -> None:
    subprocess.run(arguments, cwd=ROOT, env=env, check=True, timeout=timeout)  # noqa: S603 -- Reviewed administrative argv; no shell.


def binary(name: str) -> str:
    if name in {"gitleaks", "hadolint", "just"}:
        candidate = ROOT / ".cache/validation/bin" / name
    else:
        candidate = Path(sys.executable).parent / name
    if candidate.is_file():
        return str(candidate)
    installed = shutil.which(name)
    if installed:
        return installed
    raise ValueError(f"Missing {name}; run python3 tools/setup.py")


def validation_environment(directory: Path) -> dict[str, str]:
    # Operator inventory, Vault sources, callback plugins and connection overrides
    # must never affect a validation run. Keep the infrastructure config unchanged.
    overrides = ("ANSIBLE_", "GITLEAKS_", "HADOLINT_", "PYTEST_", "COVERAGE_", "RUFF_")
    env = {key: value for key, value in os.environ.items() if not key.startswith(overrides)}
    fixture = directory / "credentials.yml"
    fixture.write_text("vault_devices: {}\n")
    config = configparser.ConfigParser()
    config.read(ROOT / "ansible.cfg")
    for option in ("vault_password_file", "vault_identity_list"):
        config.remove_option("defaults", option)
    config["defaults"].update(
        {
            "ask_vault_pass": "False",
            "inventory": str(ROOT / "inventory.example.yml"),
            "collections_path": str(ROOT / ".collections"),
            "roles_path": str(ROOT / "roles"),
            "action_plugins": str(ROOT / "plugins/action"),
            "local_tmp": str(directory / "ansible-tmp"),
        }
    )
    path = directory / "ansible.cfg"
    with path.open("w") as stream:
        config.write(stream)
    env.update(
        ANSIBLE_CONFIG=str(path),
        ANSIBLE_NOCOLOR="1",
        HOME_VALIDATION_VAULT=str(fixture),
        PYTHONDONTWRITEBYTECODE="1",
        PIP_DISABLE_PIP_VERSION_CHECK="1",
    )
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    return env


def ansible_checks(env: dict[str, str], directory: Path, targets: list[Path] | None = None) -> None:
    # Lint every task file, including dynamic actions. Additionally import all
    # task files in their own role context so end_role and relative includes stay
    # valid while Ansible resolves their real modules without executing anything.
    if targets == []:
        print("No affected Ansible sources", flush=True)
        return
    command([binary("ansible-lint"), "--offline", *map(str, targets or [Path("playbooks"), Path("roles")])], env)
    tasks = sorted((ROOT / "roles").glob("*/tasks/*.yml"))
    if targets is not None:
        roles = {path.name for path in targets if path.parts[0] == "roles"}
        tasks = [path for path in tasks if path.parents[1].name in roles]
    harness = [
        {
            "name": "Validate every role task without execution",
            "hosts": "all",
            "gather_facts": False,
            "tasks": [
                {
                    "name": f"Parse {path.relative_to(ROOT)}",
                    "ansible.builtin.import_role": {
                        "name": path.parents[1].name,
                        "tasks_from": path.stem,
                        "rolespec_validate": False,
                    },
                }
                for path in tasks
            ],
        }
    ]
    play = directory / "all-role-tasks.yml"
    play.write_text(yaml.safe_dump(harness, sort_keys=False))
    if tasks:
        command([binary("ansible-playbook"), "--syntax-check", str(play)], env)
    print(f"Validated Ansible lint targets and {len(tasks)} role task files", flush=True)


def secret_checks(files: list[Path], env: dict[str, str], directory: Path) -> None:
    # Scan only Git-visible source copies. Never recursively scan this working
    # directory: ignored private inventory/backups/keys live beside the code.
    public = directory / "public-source"
    for relative in files:
        source = ROOT / relative
        if relative.is_absolute() or ".." in relative.parts or private_path(relative) or source.is_symlink():
            raise ValueError(f"Refusing to scan private or unsafe source path: {relative}")
        if source.is_file():
            target = public / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
    command([binary("gitleaks"), "dir", str(public), "--redact", "--no-banner"], env)


def coverage_checks(report: dict, files: list[Path]) -> None:
    """Require measured source completeness and preserve critical-file floors."""
    measured = report["files"]
    expected = {path.as_posix() for path in files if path.suffix == ".py" and path.parts[0] != "tests"}
    missing = expected - measured.keys()
    if missing:
        raise ValueError("Python source missing from coverage report: " + ", ".join(sorted(missing)))
    settings = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["home_validation"]["coverage"]
    covered = possible = 0
    for path, minimum in settings["minimum_per_file"].items():
        if path not in expected or path not in measured:
            raise ValueError(f"Critical coverage file is missing: {path}")
        summary = measured[path]["summary"]
        if summary["percent_covered"] < minimum:
            raise ValueError(f"Coverage for {path} is {summary['percent_covered']:.2f}%, requires {minimum}%")
        covered += summary["covered_lines"] + summary["covered_branches"]
        possible += summary["num_statements"] + summary["num_branches"]
    percentage = 100 * covered / possible if possible else 100
    minimum = settings["focused_fail_under"]
    if percentage < minimum:
        raise ValueError(f"Focused coverage is {percentage:.2f}%, requires {minimum}%")
    print(f"Focused branch-aware coverage: {percentage:.2f}% (minimum {minimum}%)", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--checks", nargs="+", choices=CHECKS, help="Run selected checks (repository checks always run)"
    )
    parser.add_argument(
        "--audit", action="store_true", help="Also audit locked dependencies online and all Git history"
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="Run fast tests without coverage and select Ansible checks from staged and supplied paths",
    )
    parser.add_argument("paths", nargs="*", help="Additional changed paths for --commit (supplied by pre-commit)")
    args = parser.parse_args()
    if args.commit and (args.checks or args.audit):
        parser.error("--commit cannot be combined with --checks or --audit")
    if args.paths and not args.commit:
        parser.error("paths require --commit")
    selected = args.checks or CHECKS
    errors = check_repository()
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    files = [path for path in source_files() if (ROOT / path).is_file()]
    with tempfile.TemporaryDirectory(prefix="home-validation-") as name:
        directory = Path(name)
        env = validation_environment(directory)
        for check in selected:
            print(f"\nChecking {check}...", flush=True)
            if check == "python":
                python_files = [str(path) for path in files if path.suffix in {".py", ".pyi"}]
                command([binary("ruff"), "check", *python_files], env)
                command([binary("ruff"), "format", "--check", "."], env)
            elif check == "yaml":
                paths = [str(path) for path in files if path.suffix in {".yml", ".yaml"}]
                command([binary("yamllint"), "-s", ".ansible-lint", *paths], env)
            elif check == "ansible":
                if args.commit:
                    from commit_checks import ansible_targets, staged_paths

                    targets = ansible_targets(ROOT, staged_paths(ROOT) | {Path(path) for path in args.paths})
                    ansible_checks(env, directory, targets)
                else:
                    ansible_checks(env, directory)
            elif check == "shell":
                command(["sh", "-n", "scripts/opnsense-install.sh"], env)
                command(["bash", "-n", "tools/install-php.sh"], env)
                command(["sh", "-n", "just"], env)
                command([binary("just"), "--summary"], env)
                command([binary("shellcheck"), "scripts/opnsense-install.sh", "tools/install-php.sh", "just"], env)
            elif check == "php":
                for path in sorted((ROOT / "scripts").glob("*.php")):
                    command([binary("php"), "-l", str(path)], env)
                command([binary("php"), str(ROOT / "tests/php/services-ownership.php")], env)
                command([binary("php"), str(ROOT / "tests/php/dhcp-ownership.php")], env)
                import ast

                tree = ast.parse((ROOT / "scripts/prepare-opnsense-bootstrap.py").read_text())
                for node in tree.body:
                    if isinstance(node, ast.Assign) and any(
                        isinstance(t, ast.Name) and t.id == "INSPECT" for t in node.targets
                    ):
                        fixture = directory / "bootstrap-inspect.php"
                        fixture.write_text(ast.literal_eval(node.value))
                        command([binary("php"), "-l", str(fixture)], env)
            elif check == "containers":
                from repository_checks import dockerfiles

                command([binary("hadolint"), *map(str, dockerfiles(files))], env)
            elif check == "secrets":
                secret_checks(files, env, directory)
            elif check == "tests":
                if args.commit:
                    command([sys.executable, "-m", "pytest", "-m", "not ansible_integration", "--no-cov"], env)
                    continue
                report = directory / "coverage.json"
                command(
                    [
                        sys.executable,
                        "-m",
                        "pytest",
                        "--cov",
                        "--cov-report=term-missing",
                        f"--cov-report=json:{report}",
                    ],
                    env,
                )
                coverage_checks(json.loads(report.read_text()), files)
            elif check == "dependencies":
                command([sys.executable, "-m", "pip", "check"], env)
                command([sys.executable, "tools/check-ssh.py"], env)
                from importlib.metadata import version

                from packaging.requirements import Requirement

                for filename in ["requirements.txt", "requirements-dev.txt"]:
                    locked = {}
                    for requirement in hashed_requirements(ROOT / filename):
                        pin = Requirement(requirement)
                        locked[pin.name.lower().replace("_", "-")] = version(pin.name)
                        if version(pin.name) not in pin.specifier:
                            raise ValueError(f"Installed dependency differs from {filename}: {pin.name}")
                    inputs = "requirements.in" if filename == "requirements.txt" else "requirements-dev.in"
                    for line in (ROOT / inputs).read_text().splitlines():
                        if not line.strip() or line.lstrip().startswith(("#", "-")):
                            continue
                        direct = Requirement(line.strip())
                        resolved = locked.get(direct.name.lower().replace("_", "-"))
                        if resolved is None or resolved not in direct.specifier:
                            raise ValueError(f"Direct dependency differs from {filename}: {direct.name}")
                for name, pin in json.loads((ROOT / "tools/native-tools.json").read_text()).items():
                    result = subprocess.run(  # noqa: S603 -- Reviewed administrative argv; no shell.
                        [binary(name), "version" if name == "gitleaks" else "--version"],
                        env=env,
                        capture_output=True,
                        text=True,
                        check=True,
                        timeout=15,
                    )
                    if pin["version"] not in result.stdout.split():
                        raise ValueError(f"Installed native tool differs from its pin: {name}; rerun the installer")
                for pin in yaml.safe_load((ROOT / "collections/requirements.yml").read_text())["collections"]:
                    namespace, collection = pin["name"].split(".")
                    manifest = ROOT / ".collections/ansible_collections" / namespace / collection / "MANIFEST.json"
                    if json.loads(manifest.read_text())["collection_info"]["version"] != pin["version"]:
                        raise ValueError(f"Installed collection version differs: {pin['name']}")
        if args.audit:
            command([sys.executable, "tools/check-ssh.py"], env)
            # Run every audit even when one reports a finding; do not hide existing vulnerabilities.
            failures = []
            for filename in HASHED_LOCKS:
                try:
                    command([binary("pip-audit"), "--require-hashes", "--disable-pip", "-r", filename], env)
                except subprocess.CalledProcessError:
                    failures.append(filename)
            try:
                command([binary("gitleaks"), "git", str(ROOT), "--redact", "--no-banner", "--log-opts=--all"], env)
            except subprocess.CalledProcessError:
                failures.append("Git history")
            if failures:
                raise ValueError("Security audit failed: " + ", ".join(failures))
    print("\nValidation passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        print(f"Validation failed: {error}", file=sys.stderr)
        raise SystemExit(1) from None
