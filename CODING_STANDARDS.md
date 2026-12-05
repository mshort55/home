# Coding standards

Review code and documentation changes against these judgment-based criteria. Use the repository's validation tools for mechanically enforced rules.

## Scope and ownership

Keep reusable desired-state configuration, provisioning, maintenance, backups and verification here. Temporary migration sequencing, lease holds and cutover coordination belong outside this repository.

Assess changes against the ownership and recovery boundaries defined in [GLOSSARY.md](GLOSSARY.md). Trace consumers of persisted identifiers and installation seeds before accepting cleanup or renaming. Compatibility names retain their identity even when they refer to an old migration; changing source bytes can also change an installation identity.

## Documentation and comments

Keep each fact in one authoritative place. Commands, inputs, defaults and implemented behavior belong in executable source, schemas or command help. Retain prose when it supplies reasoning, a convention or necessary manual knowledge that those sources cannot provide.

Keep implementation rationale, caveats and supporting references beside the code they explain. Repository-wide review conventions belong here. A comment should explain a surprising choice or constraint; remove commentary that merely narrates the code.

Markdown earns its maintenance cost through a specific reader task. Extend an existing owner before adding a document, and use links for navigation instead of repeating its content. When removing a document, account for its unique knowledge and incoming references, including references embedded in tools.

Keep domain definitions in the glossary, manual procedures in [manual operations](docs/manual-operations.md), and agent routing in [AGENTS.md](AGENTS.md). A context pointer names both its target and the task that requires reading it.

## Validation and review evidence

Prefer an executable check for a mechanically decidable defect. Keep formatting rules and tool exceptions with their existing configuration; review whether an exception's rationale still applies instead of maintaining a second rule list here.

Assess whether tests establish the changed behavior and relevant failure paths. When removing a generator or other supporting tool, preserve any independent validation it performs; a documentation check may also enforce a code contract.

Match completion claims to the evidence collected. Offline checks establish source and synthetic-test results; device operation, restoration and native-client connectivity need evidence from those environments. Report what was checked and any remaining uncertainty.
