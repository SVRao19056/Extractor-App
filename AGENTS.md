# Agent change policy

For every application change in this repository:

- Add or update focused tests that cover the changed behavior and meaningful edge cases.
- Run the relevant application test suite after each change.
- Run coverage for the application after the change and report measured results.
- Do not report success until the relevant tests and coverage command complete successfully.
- Apply this policy to all applications in this repository, not only the application being edited.

## Commit messages

- Start the subject of every commit containing Claude's work with `Claude : ` (for example
  `Claude : Verify report totals before reporting success`).
- Follow it with a blank line and a short plain-language summary of what changed.
- Add the matching rows to `docs/audit_trail/audit_log.md` in the same commit.
- When an agent commits autonomously, end the message with these trailer lines, after a blank line:

  ```
  Platform: <tool or application the agent runs in>, <operating system>
  Model: <model name and version> (<model ID>)
  ```

- State the platform and model that actually made the commit, as reported by the running tool. Never copy them
  from an earlier commit or guess; write `unknown` for anything the tool does not report.
- If the model is not Claude, do not use the `Claude : ` prefix; start the subject with that model's name instead.

## Database backups

- Back up the database before any change to its data or schema, and tell the user where the copy is.
- `bse` commands that change data do this themselves. Before anything else that can change it (direct SQL, a
  script, a restore), run `python scripts/bse_local.py db backup` first and stop if it fails.
- Take the same care with any new command or migration: route it through `backup_database`.
- The app keeps the newest `database.backup_retain` backups (per environment, default 10) and deletes older ones.
  Otherwise never delete a backup, and never restore one, without the user's approval.

## Delivering changes

- Never commit or push directly to `main`.
- Put each change on its own branch from an up-to-date `main`, and merge it only through a pull request.
- Say in the pull request if it includes a database migration.
- After every merged pull request, pull `main` and make sure the database was backed up (`database backup:` line).
  The `post-merge` hook does this; if it is not enabled or failed, run `python scripts/bse_local.py db backup`
  before running the new code.

## Release records and releases

- Every pull request adds its rows to `docs/features/README.md`, `docs/enhancements/README.md` or
  `docs/defects/README.md`, naming who proposed or reported it and the agent that did the work. Keep the columns,
  never reuse an ID, and set `Status` to `Merged` for work the pull request delivers.
- Release with `python scripts/release.py create <environment> --push`; labels are `<environment>-<YYYYMMDD>-<NN>`.
  Never release without the user's request, and never change or delete a release branch.

## Security policy

- Follow `docs/security_policy.md` for hashing and dependencies. Do not weaken `test_security_policy.py` or add an
  exception without the user's approval.
