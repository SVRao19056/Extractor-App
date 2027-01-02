# Root-Cause Report: Ruff Violations Reported by CI/CD (`P-083`)

## Traceability

- Prompt: [P-083](../prompts/83_ruff_ci_root_cause.md)
- Audit chain: audit entry 227
- Pull request: this governance/reporting PR
- Database migration: No

## CI Evidence

The CI/CD run executed `uv run ruff check .` and failed with 170 violations, ending with
`Process completed with exit code 1`.

The failure includes legacy and newly exposed diagnostics across the repository, for example:

- `PLR2004` magic-value comparisons;
- `PLR0912`, `PLR0913`, `PLR0915`, and `PLR0917` complexity/parameter violations;
- `PLW2901` loop-variable overwrite;
- `PLC0415` local imports;
- `I001` import ordering;
- `SIM117` nested context managers;
- `SIM300` Yoda conditions.

## Root Cause

The primary root cause was a control-plane mismatch between the repository's stated quality gate
and the CI workflow that consumed it:

1. [AGENTS.md](../../AGENTS.md) required the full Ruff code-quality suite:
   `ruff check .` and `ruff format --check .`, with every violation fixed.
2. The CI memory-quality workflow ran the full Ruff command in a step marked
   `continue-on-error: true` and labelled informational. That step could therefore report 170
   violations while the overall job continued and the step did not block merge.
3. Earlier PR work ran targeted Ruff rule families and repository-wide Ruff commands, but scoped
   follow-up PRs to critical/high/medium findings. The remaining lower-priority findings were
   deliberately deferred instead of reaching a clean full-Ruff baseline.
4. Local completion evidence was therefore not equivalent to a blocking CI gate. A repository-wide
   Ruff run was not made a mandatory pass/fail gate for each PR, and CI did not fail on the full
   lint result.
5. The attached report is a post-merge CI audit of the repository, not evidence that each violation
   was introduced by one change. Some findings existed in legacy code, but the repository-wide
   gate still must fail closed when they remain.

   ## Second-CI Import-Ordering Root Cause

   The second CI failure reported 23 `I001` violations in test and script import blocks even though
   the prior local gate used a Ruff invocation that had sorted a different import layout. The CI
   environment's `uv run ruff check .` found imports that were unsorted under Ruff's configured
   classification of local `helpers` and local `bse` modules.

   The local and CI commands used the same Ruff version, but local verification had been performed
   against a partially normalized worktree and did not reproduce CI's exact `uv run` import
   resolution. CI was the authoritative result. The fix is now applied using:

   ```powershell
   uv run ruff check . --fix
   uv run ruff check .
   ```

## Contributing Factors

- Full Ruff was treated as informational rather than blocking.
- PR-specific targeted checks did not prove `ruff check .` was clean.
- Deferred lower-priority findings were not assigned an immediate blocking work item.
- The local and CI command sets were allowed to diverge: local governance named
  `.venv/Scripts/python.exe -m ruff check .`, while CI used `uv run ruff check .`.
- There was no deterministic "full Ruff clean" status check before merge.

## Corrective Actions

1. Remove `continue-on-error: true` from the full Ruff CI step.
2. Make `uv run ruff check .` and `uv run ruff format --check .` blocking CI checks.
3. Require `ruff check .` to be clean before PR completion; do not defer violations merely because
   they are labelled low severity.
4. Require local and CI full-Ruff results to be recorded in the PR fix report.
5. Preserve targeted memory-safety checks, but do not use them as a substitute for full Ruff.
6. Run the full Ruff suite with the same Python environment and repository root in local and CI
   validation.

## Verification Plan

For every affected PR:

```powershell
..\bse-venv\Scripts\python.exe -m ruff check .
..\bse-venv\Scripts\python.exe -m ruff format --check .
```

In CI:

```yaml
uv run ruff check .
uv run ruff format --check .
```

Both commands must exit zero. A violation is not accepted as an informational warning.
