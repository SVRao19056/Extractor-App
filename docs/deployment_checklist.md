# Deployment checklist

Complete this checklist separately for Testing, Staging and Production. Development defaults to SQLite and a five-second watcher interval. Do not use real statements in Dev or Testing.

## Promotion approvals and review

- [ ] Obtain and record all required email approvals before promoting the version.
- [ ] For QA and UAT promotions, email the completed checklist to a peer for review, then email it to the next-level reporting manager for approval. Record both responses and the approval timestamp.
- [ ] For Production promotions, obtain the peer review and next-level manager approval, plus approval from two additional levels of management. Record all four approvers and timestamps.
- [ ] Keep at least four eligible, delegated approvers in the active approval distribution for each promotion. Include primary approvers and covered delegates in the request.
- [ ] Before the approval deadline, check responder availability. If an automatic Out of Office reply is received or a responder is in an all-day meeting, do not count that response as approval; assign a replacement delegate and continue to a sufficient four-person approver pool.
- [ ] Track every approval message, decline, absence, delegate assignment and escalation in the promotion record. Do not promote if an approval is pending or if the required approval chain is incomplete.
- [ ] Review the approval distribution for approvers who have left the company. Remove them, record the departure or removal in the promotion record, and require the remaining approvers to update and reassign ownership to an active replacement. Confirm the replacement before promotion.
- [ ] Re-send the checklist to replacement approvers and obtain written approval. Verify that the replacement is authorized for the target environment and approval level.

## Environment and settings

- [ ] Set `BSE_ENV` (or `--env`) to the intended environment and review `application/settings/<env>.toml`.
- [ ] Set `[watcher].poll_seconds` in that environment file. The base and local development default is `5`; valid values are integers from `1` to `3600`. A shorter interval reduces detection delay but increases filesystem and database polling; a longer interval increases the time before new files are noticed. Files still need two consecutive unchanged scans before processing.
- [ ] Set `[reports].directory` and `[reports].folder` for generated workbook output. The local default is `~/bse/reports/bse`. Provision write access and retention; report names are `MMM.xlsx`, `MMM-DD.xlsx`, or `MMM-DD_##.xlsx` for repeated runs.
- [ ] Set absolute, environment-appropriate paths for `files.inbox`, `files.archive` (processed), `files.errors`, and `files.quarantine`. Keep processed, errors and quarantine separate from the inbox and each other; provision capacity, ownership, access controls and retention policies. `files.after_success` controls one-file CLI runs; watcher runs always route SUCCESS and NO_ACTION to archive and FAILURE to errors.
- [ ] Review `files.after_success`, `validation.reconcile`, `validation.period`, logging level, file/row limits, PII rules and `pii.allow_flag_only`. Transaction descriptions are always redacted for detected matches; review false-positive trade-offs.
- [ ] Ensure inbox producers finish writing before publishing a file. Prefer writing to a temporary filename and atomically renaming to `.xlsx`; the stability scan is a safeguard, not a proof that a writer has closed the file.

## Database and secrets

- [ ] Provision the environment database and apply `database/migrations/<dialect>` using the migrator role: `python -m bse db migrate`.
- [ ] Back up the database before applying migration `0003`; it permits multiple revisions for one account/period/currency and adds the run-history view `v_import_run`.
- [ ] Provision distinct `BSE_HMAC_KEY`, `BSE_HMAC_KEY_ID` and `BSE_AUDIT_KEY` through the secret store. Never copy development keys into another environment. Set `BSE_DB_PASSWORD` for PostgreSQL and use verified TLS.
- [ ] Create the application role with least privilege after migrations. Confirm it can read `v_import_run` and write run, statement and audit records, but cannot update or delete audit events.
- [ ] Keep the owner-only user settings and PII rules outside version control; verify their source region, currency, profile and any sensitive word lists.

## Validate and operate

- [ ] Install the locked, scanned dependencies and supported Python/database versions; run the test suite against the target database dialect.
- [ ] Run `python -m bse settings validate`, then `python -m bse audit verify`.
- [ ] Start `python -m bse watch` under a dedicated, unprivileged service account and a service manager appropriate to the host. Confirm Ctrl+C/service stop is graceful and service restart/alert policies are configured.
- [ ] Drop a synthetic workbook into the inbox in non-production. Confirm one persisted run in `v_import_run`, the expected `rows_added`, PII-scrubbed `import_file_name`, and correct destination folder.
- [ ] Confirm an identical statement with a different filename reports `NO_ACTION`, changed rows create a revision, and invalid input reports `FAILURE` with a code-only reason sidecar.
- [ ] Monitor run outcomes, watcher process health, disk usage and error-folder growth. Define backup, restore, retention and incident procedures before production use.
