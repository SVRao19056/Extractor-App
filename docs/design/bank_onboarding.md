# Bank onboarding

## Workflow
1. Add the bank's name under `banks.names` in your settings file.
2. `bse bank onboard "<statement.xlsx>" --bank "<name>" --region XX --currency XXX --profile <id>`. The statement must
   parse completely; then the settings and the account (as keyed hashes) are stored. Nothing is loaded.
3. Load statements as usual. Optionally `bse bank mapping-import <file> --bank "<name>"` seeds that bank's vendors.

## Stored (migration 0015)
- `bank_registry`: bank name hash, region, currency, profile, overrides. Used for every later statement of that bank.
  A `banks.source."<name>"` block that disagrees with it is rejected (`E-BANK-SETTINGS`).
- `bank_vendor_map`: description to vendor and category per bank. Order of precedence: this map, keyword rules, shared
  master. Corrections for descriptions seen only at onboarded banks are saved here.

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
- Amounts are not converted. A report covers one currency (`--bank` chooses a bank); budget comparisons are only
  meaningful in the budget's currency.
