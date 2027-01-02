# Fix Report: Ruff Low-Severity Findings (`P-081`)

## Traceability

- Prompt: [P-081](../prompts/81_ruff_low_severity_fix.md)
- Audit chain: audit entry 224
- Database migration: No
- PR title: `[P-081] Fix low-severity Ruff violations`

## Scope

Started the post-PR #26 cleanup with low-severity context-manager, subprocess, and style findings:

- `SIM117`: nested context managers
- `SIM105`: suppressible `try`/`except`/`pass`
- `PLW1510`: missing explicit `check` argument

## Fixes

- Combined nested test context managers.
- Replaced suppressible exception blocks with `contextlib.suppress`.
- Added `check=False` to the Git subprocess wrapper.

## Validation

- Low-severity targeted Ruff check: passed.
- 76 focused watcher, pipeline, and persistence tests passed; 2 platform-specific skips.
- `git diff --check`: passed.

## Deferred

The repository still contains higher-complexity and no-magic-literal findings, including
`PLC0415`, `PLR2004`, `PLR0911`, `PLR0912`, `PLR0913`, `PLR0915`, `PLR0917`, `PLW2901`,
`SIM102`, and `SIM300`. These are intentionally deferred to subsequent focused PRs.
