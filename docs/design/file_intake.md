# File intake: folders and lifecycle

## Recommendation
Keep one inbox with a folder per **kind** of input, and keep each update kind's outcomes beneath it. The folder says
what a file is, so content never decides which code runs. Status folders are inside the same file system, so a move is
a single rename.

```
inbox/<bank>/                    statements (outcomes: processed, errors, Duplicate File beside the inbox)
inbox/unmatched_items/{processed,errors,quarantine}
inbox/budget_updates/{processed,errors,quarantine}
```
Statement outcomes stay where they were, outside the inbox, so existing settings and history keep working.

## Lifecycle
| Step | Check or action | Failure goes to |
|---|---|---|
| Wait until size and time are unchanged over two scans | avoids half-copied files | (waits) |
| Safety: `.xlsx`, zip structure, size, macros, external links | the file is not parsed before this | `quarantine` |
| Same content already in `processed` | stops old values being re-applied | `errors` |
| Back up the database | | file stays in the folder; watcher stops |
| Validate and apply in one transaction | headings, every row | `errors`, nothing changed |
| Move with a timestamped name and a `.txt` note | codes, row numbers and counts, no cell values | |

`errors` means the user can correct and resubmit. `quarantine` means the file should not be opened.

## Choices and limits
- Budget files are all-or-nothing; unmatched files apply the complete rows and skip incomplete ones.
- If the program stops between applying and moving, the file is applied again on restart: changes and unmatched rows
  give the same result, and a repeated add or delete is reported under `errors`.
- Status folders are never scanned. The former `Unmatched Items` folder is still read if it exists.
- Processed files are kept until the user deletes them.

## Per-bank source settings
`[source]` is the default; `[banks.source."<name>"]` replaces region, currency, layout profile and overrides for one
bank. `extract` and the watcher build the parsing context for the statement's bank. Vendor lists and the budget are
shared. Amounts are not converted, so a report refuses mixed currencies.
