# Deployment checklist

Complete this checklist separately for Testing, Staging and Production. Development defaults to SQLite and a five-second watcher interval. Do not use real statements in Dev or Testing.

## Environment and settings

- [ ] Set `BSE_ENV` (or `--env`) to the intended environment and review `application/settings/<env>.toml`.
- [ ] Set `[watcher].poll_seconds` in that environment file. The base and local development default is `5`; valid values are integers from `1` to `3600`. A shorter interval reduces detection delay but increases filesystem and database polling; a longer interval increases the time before new files are noticed. Files still need two consecutive unchanged scans before processing.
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
