# Budget versioning design

## Requirement
The user changes income, expense items and the category breakdown (create, update, delete). A report for a date range
must use the budget that applied then, even if the budget has since changed or been changed back.

## Choice
| Option | Verdict |
|---|---|
| Before/after diffs, replayed forwards | Small, but one missed or wrong diff corrupts every later state |
| Full copy of the budget per version | Simple, but repeats unchanged rows and hides what changed |
| **Changed rows only, each with its full new value (chosen)** | Small, shows what changed, and any state is the last value of each row up to that version |

## Tables (migration 0013)
- `budget_version`: `seq` (order), `version_id` (`V` + UTC time to the microsecond), `created_at`, `effective_from`, `reason`.
- `budget_change`: `version_id`, `entity`, `entity_key`, `operation` (add, update, delete), `data` (new value as JSON).

Entities: budget items, income, plans and exchange rates, the category tree, category and item sharing, and categories
left out of the shared total. Totals, shared amounts and dollar figures are computed, never stored. Going back to an
earlier amount creates a new version with a new identifier.

## Recording
The current budget is compared with the last version after every command that can change it, and again before each
report, so edits made directly in the database are captured too (dated when noticed). Nothing is written if nothing
changed. One command gives at most one version.

## Which version applies
- The first version applies from the start, because earlier budgets were never recorded.
- A later version applies from the local date it was recorded. Correct it with
  `bse budget version effective <id> <date>`.
- For a date, the latest recorded version already in effect applies. Each version includes all earlier changes.

## Reports
With `--from` or `--to`, `report generate` works on a temporary copy of the database holding the budget in effect on the
end date, so categories, columns, the monthly budget and the breakdown are those of that time. Each month's budget
(and the year-to-date built from it) uses the version in effect at that month's end. There is no pro-rating within a
month. The `Budget History` tab shows, per month, the version, budgeted and actual expense, budgeted income and
deposits, followed by what each version changed. `--budget current`, or no dates, uses today's budget.

## Limits
- Vendor mappings and keyword rules are not versioned: transactions are categorised with today's rules.
- Past spend in a category that did not yet exist at the end date is listed outside the major categories.
- A budget renamed by `budget import --replace` matches old and new categories by name.
- Reports require SQLite.

## For a UI
Call `bse.history.record` after each change, and use `versions`, `changes_of`, `state_at`, `version_at` and
`set_effective`.
