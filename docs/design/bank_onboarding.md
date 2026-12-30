# Bank onboarding

## Structure
```
bank
  └ account   (label, region, currency, layout profile)
        └ statements
```
## Workflow
1. Add the bank's name under `banks.names` in your settings file.
2. For **each account**: `bse bank onboard "<statement.xlsx>" --bank "<name>" --account <label> --region XX
   --currency XXX --profile <id>`. The statement must parse completely; then the profile and the account number (as a
   keyed hash) are stored, and `<inbox>/<name>/<label>/` is created. Nothing is loaded.
3. Drop later statements into the account's folder. A file there must show that account's number
   (`E-BANK-MISMATCH` otherwise). A file directly in the bank's folder is matched by its account number.
4. Optionally `bse bank mapping-import <file> --bank "<name>"` seeds that bank's vendors.

## Stored (migrations 0015, 0016)
- `bank_account_profile`: bank hash, account hash, label, region, currency, profile, overrides. The currency a
  statement must show is its account's. A `banks.source."<name>"` block naming another region is rejected
  (`E-BANK-SETTINGS`).
- `bank_vendor_map`: description to vendor and category per bank. Order of precedence: this map, keyword rules, shared
  master.

The label is stored as you type it: use a nickname such as `savings`, never an account number.

## Region independence
No country is named in the code. A region is a data file in `application/regions` (PII rules), a layout is a file in
`application/profiles` (headings, labels, dates, number format). Two general features were added for this: separate
`debit`/`credit` columns, and `digit_grouping = "indian"`.

## PII evaluation
The `pii` settings (`action`, `allow_flag_only`, `seed_min_part_len`) are not country specific and need **no change**.
Country differences belong in region packs:

| Region | Redacted by the region pack | Shipped disabled |
|---|---|---|
| PT (existing) | NIF, NIB, phone, postcode | transfer counterparty name |
| US | SSN/ITIN, ABA routing number, phone, ZIP+4 | Zelle/Venmo counterparty name |
| IN | Aadhaar, PAN, UPI ID, mobile number | UPI counterparty name |

Gaps to review with real statements: names inside descriptions (add them to the user word list), bare 5-digit ZIP and
6-digit PIN codes (too ambiguous to redact), IFSC codes (identify a branch, not a person).

## Limits
- `us_generic_v1` and `in_generic_v1` are **sample layouts**, tested only with made-up statements. Each real bank needs
  its own profile. Only `.xlsx`/`.xls` statements are read, not CSV or PDF.
- Amounts are not converted. A report covers one currency (`--bank` and `--currency` choose); budget comparisons are only
  meaningful in the budget's currency.
