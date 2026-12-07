# User PII rules

Use `pii_rules.user.toml.example` as a template for personal PII scanning rules.
The example contains fictional placeholder values only. Replace them with
fictional values when testing; do not put real personal data in a committed
example or documentation file.

## Set up a private rules file

From the `application/` directory, copy the example to the user configuration
directory, then restrict access to the copied file:

```sh
mkdir -p ~/.config/bse
cp user/pii_rules.user.toml.example ~/.config/bse/pii_rules.user.toml
chmod 600 ~/.config/bse/pii_rules.user.toml
```

The example settings file already points to
`~/.config/bse/pii_rules.user.toml` under `[pii].rules_file`. Keep the populated
file outside the repository and owner-only because it may contain sensitive
words.

## Add words to scan for

Each `[[word_list]]` block defines one rule. Put each word or phrase in the
`words` array as a quoted string, separated by commas. You can list several
values in one rule:

```toml
[[word_list]]
id = "USR-EXAMPLE-NAMES"
category = "PERSON_NAME"
words = [
  "EXAMPLE PERSON",
  "SAMPLE PERSON",
  "TEST PERSON",
]
whole_word = true
action = "redact"
```

Add another `[[word_list]]` block for a different category or action. Every
rule ID must be unique and match `USR-` followed by 1 to 40 uppercase letters,
digits, underscores, or hyphens. Each word must contain 2 to 80 non-whitespace
characters. `whole_word` is a boolean; `action` is either `"redact"` or
`"flag"`.

## Supported categories

Use one of these exact category strings:

| Category | Intended use |
| --- | --- |
| `PERSON_NAME` | Person names |
| `TAX_ID` | Tax identifiers |
| `BANK_ACCOUNT` | Bank account identifiers |
| `PHONE` | Phone numbers |
| `EMAIL` | Email addresses |
| `CARD` | Card identifiers |
| `ADDRESS_PART` | Address words or phrases |
| `ACCOUNT_LIKE` | Other account-like identifiers |
| `CUSTOM` | A custom value without a more specific category |

Choose the category that best describes the values. The category labels are
case-sensitive.

## Add a regular-expression rule

Use `[[regex]]` when a pattern is more suitable than listing exact words. This
fictional example flags reference strings:

```toml
[[regex]]
id = "USR-EXAMPLE-REF"
category = "CUSTOM"
pattern = 'REF\s?\d{6,}'
flags = ["IGNORECASE"]
action = "flag"
```

Regular-expression IDs must also be unique. Supported flags are `"IGNORECASE"`
and `"MULTILINE"`. Patterns are limited to 200 characters and are checked for
unsafe constructs when the rules file is validated.

After editing the private file, validate the configuration with:

```sh
python3 -m bse settings validate
```
