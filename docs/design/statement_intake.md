# Statement intake: bank folders and checks

## Folders
The watcher creates `<inbox>/<bank name>/` for each name under `[banks]`; a file there belongs to that bank. Files
directly in the inbox use `--bank` or the only configured bank, and otherwise wait. `extract "<bank>/<file>"` takes the
bank from the folder.

## Checks, in order
| Check | Rejects |
|---|---|
| Path, file type, size, zip structure, macros, external links, row and cell limits | Malformed or hostile files |
| Layout profile: header labels, column headings, currency | Another bank's or a made-up layout |
| Account: keyed hash of the account number (and holder) must be known for this bank | Wrong bank, unknown account, other holder (`E-BANK-MISMATCH`, `E-BANK-UNKNOWN`) |
| Running balance (`validation.reconcile`: warn by default) | Altered amounts, when set to `reject` |
| Overlap: a file covering loaded dates must contain at least one of those rows | A replacement history (`E-BANK-HISTORY`) |
| Watcher: at most `security.max_statements_per_hour` runs | A flood of files; the rest wait unread |

An account is known for a bank when registered with `bse bank enrol <file>` or already loaded under that bank.
Database backups are taken only when a file has passed and data is about to change, so rejected files cannot push
good backups out of the retained set.

## What the hashes can and cannot do
Hashes are HMAC-SHA256 with a secret key, so account numbers and bank names cannot be read back or recomputed without
it. They prove that a file names an account the user registered. They do **not** prove that the bank produced the file:
spreadsheet statements carry no signature, so someone holding a real statement or the account details could forge one.
Only download statements from the bank and keep the inbox writable by you alone.

## Denial of service
The app runs locally and has no network service for statements, so exposure is limited to files put in the inbox. The
size, structure and row limits bound the work per file; the hourly limit bounds the number. It does not protect the
disk from being filled by someone who can write to the inbox.
