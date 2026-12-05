"""Role and playbook contracts remain enforced without documentation tables."""

import pytest
import yaml


@pytest.fixture
def contract_tree(tmp_path):
    role = tmp_path / "roles/example"
    for directory in ["meta", "defaults", "tasks"]:
        (role / directory).mkdir(parents=True)
    (role / "tasks/main.yml").write_text("---\n[]\n")
    (role / "tasks/configure.yml").write_text("---\n[]\n")
    (role / "defaults/main.yml").write_text("---\n{}\n")
    (role / "meta/argument_specs.yml").write_text(
        yaml.safe_dump(
            {
                "argument_specs": {
                    "main": {
                        "options": {
                            "example_options": {
                                "type": "dict",
                                "required": True,
                                "options": {"task_action": {"type": "str", "required": True, "choices": ["configure"]}},
                            }
                        }
                    }
                }
            }
        )
    )
    (tmp_path / "playbooks").mkdir()
    return tmp_path


def write_play(root, role):
    (root / "playbooks/example.yml").write_text(yaml.safe_dump([{"hosts": "example", "roles": [role]}]))


def test_named_and_generic_entry_points_need_no_markdown(load_module, contract_tree):
    checks = load_module("tools/repository_checks.py")
    for role in ["example", {"role": "example", "example_options": {"task_action": "configure"}}]:
        write_play(contract_tree, role)
        checks.check_role_contracts(contract_tree)
    assert not (contract_tree / "docs").exists()


@pytest.mark.parametrize(
    "role",
    ["unknown", {"role": "example", "example_options": {"task_action": "unknown"}}],
)
def test_entry_points_reject_unknown_roles_and_actions(load_module, contract_tree, role):
    checks = load_module("tools/repository_checks.py")
    write_play(contract_tree, role)
    with pytest.raises(ValueError, match="unknown role or action"):
        checks.check_role_contracts(contract_tree)


@pytest.mark.parametrize("change", ["optional", "default", "missing_action", "defaulted_options", "mismatched_default"])
def test_role_contract_regressions_are_rejected(load_module, contract_tree, change):
    checks = load_module("tools/repository_checks.py")
    role = contract_tree / "roles/example"
    path = role / "meta/argument_specs.yml"
    spec = yaml.safe_load(path.read_text())
    options = spec["argument_specs"]["main"]["options"]
    action = options["example_options"]["options"]["task_action"]
    if change == "optional":
        action["required"] = False
    elif change == "default":
        action["default"] = "configure"
    elif change == "missing_action":
        (role / "tasks/configure.yml").unlink()
    elif change == "defaulted_options":
        (role / "defaults/main.yml").write_text("example_options: {task_action: configure}\n")
    else:
        options["example_timeout"] = {"type": "int", "default": 10}
        (role / "defaults/main.yml").write_text("example_timeout: 20\n")
    path.write_text(yaml.safe_dump(spec))
    with pytest.raises(
        ValueError,
        match=r"explicitly required|public task files differ|must not be defaulted|argument/default mismatch",
    ):
        checks.check_role_contracts(contract_tree)
