# User manual

How to load bank statements and update your data by dropping spreadsheets into the inbox.

- [Before you start](#before-you-start)
- [The inbox folders](#the-inbox-folders)
- [Bank statements](#bank-statements)
- [Unmatched items](#unmatched-items)
- [Budget updates](#budget-updates)
- [Tracking a file](#tracking-a-file)
- [Banks in different countries or currencies](#banks-in-different-countries-or-currencies)

## Before you start
Run these from the repository folder, using your Python environment. Start the watcher and leave it running:

```
python scripts/bse_local.py watch
```

It creates the folders below. The inbox is `bse\inbox` in your user folder unless your settings say otherwise.

## The inbox folders
```
inbox/
  <Bank name>/            bank statements, one folder per bank in your settings
  unmatched_items/        corrections that update the Conversion Ranges list
    processed/  errors/  quarantine/
  budget_updates/         changes to budget items and income
    processed/  errors/  quarantine/
```
Drop a file directly into the folder. Do not put files into `processed`, `errors` or `quarantine` yourself. Only
`.xlsx` files are accepted. A file is picked up once it has stopped changing, usually within a few seconds.

## Bank statements
Save the statement exactly as your bank exports it into the folder with your bank's name. For an account you have never
loaded, register it once first: `python scripts/bse_local.py bank enrol "Bank name/file.xlsx"`. Finished statements
move to the `processed`, `errors` or `Duplicate File` folders beside the inbox.

## Unmatched items
When a report finds descriptions without a vendor or category, it writes `<report name>-unmatched.xlsx` next to the
report.

| Column | What to do |
|---|---|
| Transaction Name | Leave unchanged |
| Vendor Name | Type the vendor |
| Category | Type the category, spelled as in your category list |

1. Fill both columns. Rows with either one blank are skipped and stay unmatched.
2. Keep the tab name (`Unmatched Items`) and the headings.
3. Save the file into `inbox/unmatched_items/`.
4. Wait for it to move to `processed`, then generate the report again.

## Budget updates
1. Get a sheet that lists your current items and income:
   `python scripts/bse_local.py budget template budget-changes.xlsx`
2. Put a word in **Action** on each row you want to change. Rows with no Action are ignored.
3. Save the file into `inbox/budget_updates/`.

| Column | add | change | delete |
|---|---|---|---|
| Action | `add` | `change` | `delete` |
| Type | `item` or `income` | same | same |
| Plan (items) | blank means the first plan | must match | must match |
| Description | required | must match | must match |
| Major Category, Minor Category (items) | required, must already exist | must match | must match |
| Payment Frequency (items) | `Weekly`, `Monthly`, `Quarterly`, `Bi-Yearly` or `Yearly` | new value, or blank to keep | ignored |
| Amount | amount per payment | new value, or blank to keep (items) | ignored |

Keep the tab name (`Budget Updates`) and headings. Leave Plan, categories and frequency blank on income rows.

Examples:

| Action | Type | Plan | Description | Major Category | Minor Category | Payment Frequency | Amount |
|---|---|---|---|---|---|---|---|
| add | item | | Gym | Health | Doctor | Monthly | 30 |
| change | item | | Gym | Health | Doctor | | 35 |
| delete | item | | Gym | Health | Doctor | | |
| add | income | | Salary | | | | 2000 |

**All rows apply, or none.** If one row is wrong, nothing changes. To add a category first, use
`python scripts/bse_local.py category add "Name" --parent "Major name"`.

Every change is versioned: a report for an earlier period still uses the budget of that time. To check:
`python scripts/bse_local.py budget version list`. Without the watcher you can run
`python scripts/bse_local.py budget apply budget-changes.xlsx`.

## Tracking a file
The watcher prints one line per file, and each handled file is renamed with the date and time, next to a `.txt` note.

| Folder | Meaning | What to do |
|---|---|---|
| `processed` | Applied | Nothing. The note shows the counts |
| `errors` | Read, but not applied | Read the note (it names row numbers), correct the file, drop it in again |
| `quarantine` | Not safe to open: not a real `.xlsx`, macros, external links or too large | Do not open it. Create a fresh file from the report or template |

A file that was already applied is refused if dropped again. The database is backed up before a file is applied.
Processed files hold your financial data: delete old ones when you no longer need them.

## Banks in different countries or currencies
Region, currency and statement layout are set per bank in your own `.config\bse\user_settings.toml`:

```toml
[source]                         # used by banks without their own block
region   = "PT"
currency = "EUR"
profile  = "pt_montepio_v1"

[banks]
names = ["Bank A", "Bank B"]

[banks.source."Bank B"]          # only for Bank B
region   = "PT"
currency = "EUR"
profile  = "pt_montepio_v1"
# overrides = { decimal_separator = "," }   # only if the layout allows it
```
The region and layout must be ones the app supports (`application/regions`, `application/profiles`); today that is one
of each. A report refuses to combine statements in different currencies, because amounts are not converted.
