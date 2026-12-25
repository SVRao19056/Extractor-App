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
