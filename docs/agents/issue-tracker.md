# Issue tracker: GitHub

Issues and specs for this repo live in GitHub Issues for `mshort55/home`. Use the `gh` CLI from the repository directory.

## Conventions

Before the first issue creation in a session, run `gh repo view --json nameWithOwner`. The target must be `mshort55/home`; if it differs, resolve the mismatch before writing.

Use `--repo mshort55/home` to select the target explicitly. Store multiline bodies in a temporary file and pass `--body-file <file>`.

- Create: `gh issue create --title "<title>" --body-file <file>`.
- Read: `gh issue view <number> --json number,title,body,labels,comments`.
- List: `gh issue list --state open --limit 100 --json number,title,body,labels,comments`. Apply label filters as needed and fetch further results when the result limit is reached.
- Comment: `gh issue comment <number> --body-file <file>`.
- Apply or remove labels: `gh issue edit <number> --add-label "<label>"` or `--remove-label "<label>"`.
- Close: post the explanation with `gh issue comment`, then run `gh issue close <number>`. Keep commenting separate so explanations are also recorded on already-closed issues.

Use the role mappings in [triage-labels.md](triage-labels.md).

## Parent issues and blockers

Create a child with `gh issue create --parent <parent> --title "<title>" --body-file <file>`, or link an existing child with `gh issue edit <parent> --add-sub-issue <child>`.

Record native issue dependencies with `gh issue edit <child> --add-blocked-by <blocker>`. For a new issue, use `gh issue create --blocked-by <number>,<number>` with the title and body.

To count open blockers, run:

```bash
gh api repos/mshort55/home/issues/<number> --jq .issue_dependencies_summary.blocked_by
```

A ticket is startable when every blocker is closed. If native relationships are unavailable, put `Part of #<parent>` and `Blocked by: #<number>, #<number>` at the top of the child body. Add children to a task list in the parent.

## Pull requests as a triage surface

**PRs as a request surface: no.**

If enabled later, use `gh pr` commands to read, comment, label, and close PRs. Read both the PR body and comments, and inspect `gh pr diff <number>`.

GitHub issues and PRs share a number space. Resolve ambiguous references with `gh pr view <number>`, falling back to `gh issue view <number>`.

## Skill operations

When a skill says "publish to the issue tracker", create a GitHub issue. When it says "fetch the relevant ticket", read the referenced issue with its labels and comments.

For `wayfinder`, use one map issue and child issues:

- Map: label the issue `wayfinder:map`; keep Notes, Decisions-so-far, and Fog in its body.
- Child: link a sub-issue to the map and label it `wayfinder:<type>`, where type is `research`, `prototype`, `grilling`, or `task`.
- Frontier: select the first open child in map order with no assignee and no open blocker. Use the parent's task list when sub-issues are unavailable.
- Claim: run `gh issue edit <number> --add-assignee @me` before starting work.
- Resolve: comment with the answer, close the child, then append a summary and link to the map's Decisions-so-far.

Create any required wayfinder labels when that workflow is first used.
