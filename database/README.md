# Database

| Path | Purpose |
|------|---------|
| `migrations/sqlite/` | Development schema (tested) |
| `migrations/postgres/` | Testing, Staging and Production schema (**untested**: no server or driver was available) |
| `roles/postgres_roles.sql` | Least-privilege roles template (**untested**) |

Tables: `extract_run`, `statement`, `statement_transaction`, `pii_finding`, `source_heading_map`, `audit_event` (append-only), `schema_migration`.
Money is stored as integer minor units with the currency code on the statement. Column list, keys and indexes: `docs/design/04_LLD.md` section 5.

## Applying migrations
```bash
python3 scripts/devtool.py bse db migrate      # uses your dev settings; migrations are found in database/migrations/<dialect>
```
Migration files are never edited after they are applied: their checksums are recorded and a change stops the application (`E-DB-SCHEMA`).
Add a new numbered file instead. Set `BSE_MIGRATIONS_DIR` only when the repository layout is not available.
This folder holds **no data**: databases, backups and statements never go into the repository.
