---
name: verify-home-validation
description: Capture offline validation evidence for repository, lint, privacy or test changes.
---

# Verify home validation

Use the [drive helper](scripts/drive) from the repository root. Read its `FEATURES` mapping to select the required scope; `full-offline` selects the complete offline suite. Live playbooks and online audits are separate operations.

1. Run `.agent/skills/verify-home-validation/scripts/drive doctor`. Continue when it reports `doctor: ok`.
2. Run `.agent/skills/verify-home-validation/scripts/drive run <feature>`. Allow one validation run at a time in this checkout; test runs share coverage files.
3. Inspect `command.txt`, `stdout.txt`, `stderr.txt`, `exit-code.txt` and `git-status-same.txt` in the printed evidence directory. Require exit code `0`, `Validation passed.`, the selected check's output, and unchanged Git status. Investigate stderr before claiming success.
4. Report the command, result and evidence directory. Preserve the evidence. Run `.agent/skills/verify-home-validation/scripts/drive cleanup` if a verification process needs stopping.

The repository gate passes silently before selected checks begin. A gate failure is a failed run, not a skipped check. Match stable success markers rather than timestamps, file counts or coverage percentages.

Use the runner's source-copy scan for secret checking; scanning the checkout directly would include ignored private files. Full offline validation establishes syntax and synthetic-test results. Live behavior, native Mac compatibility, restoration and online dependency auditing require their own evidence.
