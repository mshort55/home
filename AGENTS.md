# Agent instructions

## Review

Before reviewing code or documentation changes, read [CODING_STANDARDS.md](CODING_STANDARDS.md).

## Validation and operations

Run `./just validate` for offline source checks. When a task requires retained CLI validation evidence, follow [.agent/skills/verify-home-validation/SKILL.md](.agent/skills/verify-home-validation/SKILL.md).

Before operating infrastructure, inspect the selected action's prerequisites, side effects and verification. Check-mode behavior is action-specific; local trust preparation can write even during a remote read-only check. Use actual read-back to establish the result of an apply.

For initial trust, physical installation, native-client acceptance or recovery after an interrupted operation, read [docs/manual-operations.md](docs/manual-operations.md).

Keep real inventory, credentials and generated artifacts private and Git-ignored. Use synthetic values in source and shared output, mode 0700 for private directories and 0600 for files. Suppress secret-bearing task output and diffs. Verify SSH/TLS identities independently and scope compatibility exceptions to the affected device.

## Agent skills

### Issue tracker

Track issues and specs in GitHub Issues for `mshort55/home`. Before tracker operations, read `docs/agents/issue-tracker.md`.

### Triage labels

Use the default five-role vocabulary. Before triaging issues, read `docs/agents/triage-labels.md`.

### Domain docs

Use a single-context layout. Before exploring the codebase, read `docs/agents/domain.md`.
