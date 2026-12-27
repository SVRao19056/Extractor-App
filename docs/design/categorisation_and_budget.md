# Categorisation and budget design

## Tables
| Table / view | Holds |
|---|---|
| `category` | One tree (`parent_id`, any depth). Roots are the report's major category columns. |
| `vendor_rule` | Keyword, merchant, category, order (`line_no`). |
| `vendor_master`, `vendor_ignore` | Statement description to vendor and category; ignore list. |
| `budget_plan`, `budget_item`, `payment_frequency` | Yearly plans; only the amount per frequency is stored. |
| `category_sharing` | Default multiplier for a category and its branches. |
| `item_sharing` | One row per budget item; `NULL` follows the category, 1 is not shared, 2 is an equal split. |
| `supplement_item`, `period_adjustment`, `share_exclusion` | Inputs entered by the user. |
| `statement_transaction`, view `income_deposited` | Transactions; deposits are the positive amounts. |

## Requirement: keyword rules
1. A rule applies when the description **contains** its keyword, ignoring case and repeated spaces.
2. The first matching rule (by order) wins and **overrides** the vendor master. The master is the fallback.
3. A transaction resolved by a rule is not reported as unmatched.
4. Vendor and category are resolved when the report is generated, so rule changes apply to the next report.
5. In `Conversion Ranges`, columns B and C show the applied values and D and E the master's values.
6. A rule category outside the tree is listed as spend not in a major category.

Commands: `bse rule list`, `bse rule set KEYWORD --merchant M --category C`, `bse rule delete KEYWORD`.
`bse mapping seed` replaces the rules with those in the workbook.

## Requirement: shared budget
- Item multiplier = its own setting, else the nearest category default up the tree, else 1.
- **Shared budget** = sum over the items of monthly amount x multiplier, when at least one multiplier exceeds 1.
  Otherwise it is blank.
- **Budget** = shared budget when present, else monthly total. It is computed, never stored.
- Every parent totals its branches, so a shared item raises its ancestors' shared budget too.

Example (illustrative amounts): items of 100 and 20 in one category, the first with multiplier 2 and the second
following a category with no default, give a monthly total of 120 and a shared budget of 220.

Import adds category defaults found in the budget workbook and a row for each new item. It never overwrites an existing
setting, and it names settings whose item no longer exists (for example after a rename).

Commands: `bse share list`, `bse share item MAJOR DESCRIPTION --multiplier 2`,
`bse share category NAME --multiplier 2`; `--inherit` removes a setting.

## Category tree
The budget import reads parent relations; `bse category list|add|rename|move|delete` maintains them. The monthly budget
in the report has one row per category, totalled from its items and branches. Because totals follow the tree, an item
counts under the parent of its minor category, even if the workbook lists it under another major category.

## Monthly budget display
Only major categories show at first. Lower levels are collapsed row groups under their parent; in a UI this becomes an
accordion built from `budget_tree` (`id`, `parent_id`, `depth`). `report generate` stops when the database holds no bank
transactions.

## Period tab
- The tab name and headings use the entered `--from` and `--to` dates; a date not entered comes from the latest
  statement's first or last transaction.
- One row gives spend per major category for the whole period, adjustments included. There are no per-month or
  budget-remaining rows on this tab.

## Report tabs and verification
- Every tab carries the report period in its title heading. `Original Transactions` lists the database transactions for
  the range, with their source. The rolling summary stops at the end date and counts bank transactions only; the period
  tab also includes manual adjustments.
- `report generate` checks the finished workbook before reporting success: rows against category columns, totals, the
  period spend row, unplaced spend, deposits, the monthly budget, and that every database transaction in the range is
  listed. A failing file is renamed `<name>-FAILED.xlsx` and the command exits with code 1.
- `report verify <file> [--all-transactions]` runs the workbook checks on an existing report. The checks read only the
  workbook; they do not show that a statement is complete or a category correct.

## Transaction source and rejected files
- Each imported transaction stores an HMAC-SHA256 of the bank name (names in `[banks]` of the user settings; key kept
  outside the database and repository). Changing the key stops stored sources from matching.
- Rejected files are renamed `<name>_<from>_to_<to>_<run-GUID>.xlsx.error`.

## Toward a UI
`bse.categories`, `bse.budget`, `bse.mapping` and `bse.summary.rolling_summary` work without a spreadsheet; the workbook
writers render their results. The period tab's layout totals are still computed inside its writer.

The report's `Conversion Ranges` tab has columns A to E only. Unmatched items go to the unmatched workbook, and the
ignore list stays in the database.

Source: with one name under `[banks]`, `extract` uses it and `report generate` fills it in on older transactions that
have none (after a backup). Only the keyed hash is stored. The real name belongs only in the user's own settings file.
