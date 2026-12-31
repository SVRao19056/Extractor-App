# User manual

Follow the parts in order the first time. After that, use [Every time](#every-time).

- [Part 1: One-time setup](#part-1-one-time-setup)
- [Part 2: Start the watcher](#part-2-start-the-watcher)
- [Part 3: Load a bank statement](#part-3-load-a-bank-statement)
- [Part 4: Make the report](#part-4-make-the-report)
- [Add another bank](#add-another-bank)
- [Unmatched items](#unmatched-items)
- [Budget updates](#budget-updates)
- [Tracking a file](#tracking-a-file)
- [Every time](#every-time)
- [If something goes wrong](#if-something-goes-wrong)
- [Banks in different countries or currencies](#banks-in-different-countries-or-currencies)

## How to read this manual
- Commands are for **Windows PowerShell**. Type or paste **one line at a time** and press **Enter**.
- Wait until the prompt (a line ending in `>`) comes back before the next line.
- **You should see** tells you what success looks like. If you see something else, go to
  [If something goes wrong](#if-something-goes-wrong).
- On macOS or Linux, use `/` in paths and `../bse-venv/bin/python` instead of `..\bse-venv\Scripts\python.exe`.

### Open a terminal in the right folder
1. Start **VS Code**.
2. Choose **File > Open Folder** and pick the repository folder (the one that contains `application`, `docs` and
   `scripts`).
3. Choose **Terminal > New Terminal**.
4. Type this and press Enter:
   ```
   dir scripts\bse_local.py
   ```
   **You should see** `bse_local.py` listed. If you see "Cannot find path", you opened the wrong folder.

## Part 1: One-time setup
Do this once on each computer. You need [Python](https://www.python.org/downloads/) 3.11 or newer and
[Git](https://git-scm.com/downloads).

### 1.1 Install
```
python --version
python -m venv ..\bse-venv
..\bse-venv\Scripts\python.exe -m pip install --require-hashes -r application/requirements.lock
```
**You should see** a version of 3.11 or higher, then `Successfully installed`. A "new release of pip" notice is harmless.

### 1.2 Create your settings (skip any file you already have)
**Already have `user_settings.toml` from an earlier version?** Convert it, then skip to 1.3:
```
..\bse-venv\Scripts\python.exe scripts/bse_local.py settings convert
```
**You should see** `written:` lines. Your old files are kept.

Check first:
```
dir $HOME\.config\bse
```
If `user_settings.yaml` is **not** listed:
```
mkdir $HOME\.config\bse -Force
copy application\user\user_settings.yaml.example $HOME\.config\bse\user_settings.yaml
copy application\user\pii_rules.user.yaml.example $HOME\.config\bse\pii_rules.user.yaml
notepad $HOME\.config\bse\user_settings.yaml
```
In Notepad, find the line `- My Bank` under `names:`, replace `My Bank` with your bank's name, keeping the spaces and
the dash in front, then **Save** and close.

If `dev.env` is **not** listed:
```
..\bse-venv\Scripts\python.exe scripts/bse_local.py keys init --env dev
```
**You should see** `dev key file written`. Ignore the words "Load it with: source"; the script loads it for you.

> **Keep `dev.env` safe and never replace it.** It holds the keys that match your stored data. Copy it to a secure
> place.

### 1.3 Check the settings and create the database
```
..\bse-venv\Scripts\python.exe scripts/bse_local.py settings validate
..\bse-venv\Scripts\python.exe scripts/bse_local.py db migrate
```
**You should see** `settings OK`, then `migrations applied` (or no new migrations).

### 1.4 Load your budget and your vendor list (first time only)
Make a folder **next to** the repository folder, not inside it, and copy your two workbooks there as `budget.xlsx`
(your budget) and `manual.xlsx` (your expense workbook):
```
mkdir ..\bse_update -Force
explorer ..\bse_update
```
Then:
```
..\bse-venv\Scripts\python.exe scripts/bse_local.py budget import ..\bse_update\budget.xlsx
..\bse-venv\Scripts\python.exe scripts/bse_local.py mapping seed ..\bse_update\manual.xlsx
```
**You should see** a line starting `major=` and a line starting `master=`.
If the first says `categories already exist`, your budget is already loaded: carry on.
**Run `mapping seed` only once.** Running it again discards the vendor corrections you made later.

## Part 2: Start the watcher
The watcher picks up files you drop into the inbox. **If you are loading a new bank account, do
[Part 3, step 3.2](#32-register-a-new-account-first-time-for-each-account) before this.**

```
..\bse-venv\Scripts\python.exe scripts/bse_local.py watch
```
**You should see** `watcher started`. The terminal now stays busy. **Leave it open.** For other commands, open a second
terminal (**Terminal > New Terminal**). To stop the watcher, click in its terminal and press **Ctrl+C**.

## The inbox folders
The watcher creates these in `bse\inbox` inside your user folder. To open it:
```
explorer $HOME\bse\inbox
```
```
inbox\
  <your bank's name>\     bank statements
  unmatched_items\        your vendor and category corrections
    processed\  errors\  quarantine\
  budget_updates\         your budget changes
    processed\  errors\  quarantine\
```
Put files **directly** into the folder named in each part below, never into `processed`, `errors` or `quarantine`.

## Part 3: Load a bank statement
### 3.1 Download it
Download the statement from your bank as an **Excel `.xlsx`** file. Do not open and re-save it.

### 3.2 Register a new account (first time for each account)
Skip this if you have loaded statements for this account before.
1. If the watcher is running, stop it (**Ctrl+C**).
2. Open the inbox (`explorer $HOME\bse\inbox`). If there is no folder with your bank's name, create it, spelled exactly
   as in your settings.
3. Copy the statement into that folder.
4. Run this, replacing `My Bank` and `statement.xlsx` with your names, and keeping the quotation marks:
   ```
   ..\bse-venv\Scripts\python.exe scripts/bse_local.py bank enrol "My Bank/statement.xlsx"
   ```
   **You should see** `account registered for this bank`.
5. [Start the watcher](#part-2-start-the-watcher). It loads the file that is already there.

### 3.3 Load later statements
With the watcher running, copy the statement into your bank's folder.

**You should see**, in the watcher's terminal, `status=COMPLETED` and `rows_loaded=` with a number. The file then
disappears from the folder; a copy is in `bse\processed`. `status=DUPLICATE` means you had already loaded those rows,
which is fine.

## Part 4: Make the report
In the second terminal:
```
..\bse-venv\Scripts\python.exe scripts/bse_local.py report generate --template ..\bse_update\manual.xlsx
```
**You should see** `transactions:`, `verification: ... checks passed` and `report generated:` followed by the file's
location. To open the reports folder:
```
explorer $HOME\bse\reports\bse
```
For chosen dates, add them to the end of the command: `--from 2026-11-24 --to 2026-12-06`.
If the report is named `...-FAILED.xlsx`, do not use it; keep the messages and ask for help.

## Add another bank
Do this for **each account**, including a second account at the same bank.

1. For a new bank, open your settings (`notepad $HOME\.config\bse\user_settings.yaml`), add a line under `names:` with
   the same spacing, such as `- Second Bank`, and save.
2. Stop the watcher (**Ctrl+C**). Copy one statement of the account directly into `bse\inbox`.
3. Onboard it, changing the file name, bank name, account nickname and codes:
   ```
   ..\bse-venv\Scripts\python.exe scripts/bse_local.py bank onboard statement.xlsx --bank "Second Bank" --account savings --region PT --currency EUR --profile pt_montepio_v1
   ```
   **You should see** `bank onboarded:` and the folder to use. Use a nickname for `--account`, not the account number.
4. Move the statement into `bse\inbox\Second Bank\savings\` and start the watcher.
5. To report one bank or one currency, add `--bank "Second Bank"` or `--currency USD` to the report command.

Layout files are in `application\profiles`. `us_generic_v1` and `in_generic_v1` are samples: if your bank's columns or
labels differ, onboarding is rejected and you need a layout made for that bank.

## Unmatched items
When the report finds descriptions without a vendor or category, it also writes `<report name>-unmatched.xlsx`.

1. Open that file.
2. On each row, type a **Vendor Name** and a **Category**. Do not change **Transaction Name**, the headings or the tab
   name. Rows with either box empty are skipped.
3. Spell the category as it appears in your category list:
   ```
   ..\bse-venv\Scripts\python.exe scripts/bse_local.py category list
   ```
4. **Save**, then close the file.
5. With the watcher running, copy it into `bse\inbox\unmatched_items\`.
6. **You should see** `status=PROCESSED` with `updated=` and `skipped=`.
7. [Make the report](#part-4-make-the-report) again.

## Budget updates
1. Make a sheet listing your current items and income:
   ```
   ..\bse-venv\Scripts\python.exe scripts/bse_local.py budget template ..\bse_update\budget-changes.xlsx
   ```
   If it says the file already exists, use a new name.
2. Open it. In column **Action**, type `add`, `change` or `delete` on each row you want to change. Leave the others
   empty. To add, type a new row at the bottom.
3. Fill in the columns:

| Column | add | change | delete |
|---|---|---|---|
| Action | `add` | `change` | `delete` |
| Type | `item` or `income` | leave as is | leave as is |
| Plan (items) | empty means the first plan | leave as is | leave as is |
| Description | type it | leave as is | leave as is |
| Major Category, Minor Category (items) | type existing ones | leave as is | leave as is |
| Payment Frequency (items) | `Weekly`, `Monthly`, `Quarterly`, `Bi-Yearly` or `Yearly` | new value or unchanged | ignored |
| Amount | amount for each payment | the new amount | ignored |

Examples (income rows leave Plan, the categories and Frequency empty):

| Action | Type | Plan | Description | Major Category | Minor Category | Payment Frequency | Amount |
|---|---|---|---|---|---|---|---|
| add | item | | Gym | Health | Doctor | Monthly | 30 |
| change | item | | Gym | Health | Doctor | | 35 |
| delete | item | | Gym | Health | Doctor | | |
| add | income | | Salary | | | | 2000 |

4. **Save**, then close the file.
5. With the watcher running, copy it into `bse\inbox\budget_updates\`.
6. **You should see** `status=PROCESSED` with `add=`, `change=` and `delete=`.

**All rows apply, or none.** To add a new category first:
```
..\bse-venv\Scripts\python.exe scripts/bse_local.py category add "New name" --parent "Health"
```
Reports for earlier periods keep using the budget of that time.

## Tracking a file
Each file from `unmatched_items` or `budget_updates` is renamed with the date and time and moved, with a `.txt` note
beside it.

| Folder | Meaning | What to do |
|---|---|---|
| `processed` | Applied | Nothing |
| `errors` | Read, but not applied | Open the `.txt` note; it names the row numbers. Correct the file and copy it in again |
| `quarantine` | Not safe to open (not a real `.xlsx`, macros, external links or too large) | **Do not open it.** Start again from a fresh report or template |

A rejected **bank statement** goes to `bse\errors` instead, with a `.reason` file giving a code.

## Every time
1. Open the terminal in the repository folder.
2. Start the watcher and leave it running.
3. Copy the statement into your bank's folder; wait for `status=COMPLETED`.
4. In a second terminal, make the report.
5. If there is an unmatched file, fill it in, drop it into `unmatched_items`, and make the report again.

## If something goes wrong
| You see | Do this |
|---|---|
| `>>` instead of the normal prompt | Press **Ctrl+C**, then paste the whole line again |
| `bse: error: unrecognized arguments` or `expected one argument` | Do not type `bse` alone; use the full lines in this manual |
| `ModuleNotFoundError` | Run step 1.1 again, and use `..\bse-venv\Scripts\python.exe`, not `python` |
| `No such file or directory` for a workbook | Check the name with `dir ..\bse_update` |
| `E-BANK-UNKNOWN` | Register the account (step 3.2). Copy your original download in again |
| `E-BANK-MISMATCH` | The file is in the wrong bank's folder, or belongs to another account holder |
| `E-CFG-BANK` | The bank name differs from `names` in your settings |
| `no bank transactions` | Load a statement first (Part 3) |
| `keys for this environment` or a missing key | Check that `dev.env` is in `$HOME\.config\bse` |

When asking for help, copy the command and everything printed after it. **Never send `dev.env`, account numbers or your
statements.**

## Banks in different countries or currencies
Region, currency and statement layout are set per bank in `$HOME\.config\bse\user_settings.yaml`:

```yaml
source:                          # used by banks without their own block
  region: PT
  currency: EUR
  profile: pt_montepio_v1

banks:
  names:
    - Bank A
    - Bank B
  source:
    "Bank B":                    # only for Bank B
      region: PT
      currency: EUR
      profile: pt_montepio_v1
```
Indent with spaces, never tabs, and keep the same spacing within a block.
The region and layout must be ones the app supports (`application/regions`, `application/profiles`); today that is one
of each. A report refuses to combine different currencies, because amounts are not converted.
