# Home infrastructure automation

Ansible playbooks for household infrastructure, development systems, backups and recovery.

## Start here

From the repository root, with Python 3.12 or later:

```bash
python3 tools/setup.py
./just
```

On macOS, install Homebrew and Apple's command-line tools first. Setup prepares the native runtime and validation environments; `./just` lists the available commands.

Read [AGENTS.md](AGENTS.md) for agent guidance, [CODING_STANDARDS.md](CODING_STANDARDS.md) for review criteria, and [GLOSSARY.md](GLOSSARY.md) for domain language. Find an operation in `playbooks/`, then follow its selected role action. Inputs live in the role's `meta/argument_specs.yml`, defaults in `defaults/main.yml`, and example declarations in `inventory.example.yml`.

For initial trust, physical installation, native-client checks or recovery, read [manual operations](docs/manual-operations.md). The [isolated DHCP packet test](tests/integration/README.md) has a separate container recipe.

The [pre-commit hook](.pre-commit-config.yaml) runs fast source checks and tests. Run `./just validate` for full offline validation, including Ansible checks, dependency verification, local Ansible integration tests and coverage gates, as [CI](.github/workflows/validation.yml) does. For retained validation evidence, use the [verification skill](.agent/skills/verify-home-validation/SKILL.md).
