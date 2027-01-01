# User Settings & Local Secret Storage Recommendations

To keep personal bank names, PII exclusion lists, and cryptographic development keys out of version control and away from automated workspace scanners, store all user-level configuration files **outside** the Git repository and load secrets on demand.

---

## 1. Recommended Directory Layout (Outside the Git Repository)

Store your personal settings and helper scripts in a dedicated local folder outside your repository checkout (for example, `C:\dev\App-Settings\Extraction-App` on Windows or `~/app-settings/extraction-app` on macOS/Linux):

```text
C:\dev\App-Settings\Extraction-App\
├── user_settings.yaml       # Region, currency, default profile, PII action, bank names
├── pii_rules.user.yaml      # Custom word lists and regex patterns (USR-*)
└── Use-BseKeys.ps1          # Terminal helper that reads secrets from Windows Credential Manager
```

### Why Avoid Default `~/.config/bse`?
* **Predictable path inference:** Automated tools and AI assistants frequently inspect `~/.config/` by default.
* **Windows ACL behavior:** On Windows (`os.name == "nt"`), `settings.py` skips POSIX `0600`/`0700` permission checks (`check_perms`). Placing settings in a dedicated folder lets you apply explicit NTFS access control rules (`icacls`) restricted to your user account and `SYSTEM`.

---

## 2. Environment Variables for Custom Paths

Point `bse` to your external folder using environment variables (never hardcode personal paths in repository files):

| Variable | Purpose | Example Value |
| :--- | :--- | :--- |
| `BSE_USER_SETTINGS` | Full path to `user_settings.yaml` | `C:\dev\App-Settings\Extraction-App\user_settings.yaml` |
| `BSE_KEY_DIR` | Directory where `bse keys init` writes `dev.env` before migration | `C:\dev\App-Settings\Extraction-App` |

### Lock Down Folder Permissions (Windows PowerShell)
```powershell
icacls "C:\dev\App-Settings\Extraction-App" /inheritance:r /grant:r "\${env:USERNAME}:(OI)(CI)F" "SYSTEM:(OI)(CI)F"
```

---

## 3. Recommended `user_settings.yaml` Template

Use `user_settings.yaml` (YAML is the primary format; `.toml` is legacy fallback only) with `schema_version: 1`:

```yaml
schema_version: 1

source:
  region: PT
  currency: EUR
  profile: pt_montepio_v1

pii:
  action: redact
  rules_file: C:/dev/App-Settings/Extraction-App/pii_rules.user.yaml

banks:
  # First entry is the default bank; pass --bank <name> for additional banks
  names:
    - PrimaryBank
    - SecondaryBank

  # Only list banks whose region, currency, or layout profile differs from [source]
  source:
    SecondaryBank:
      region: US
      currency: USD
      profile: us_first_tech_v1
```

### Configuration Rules to Remember
* **ISO codes:** Use 2-letter ISO 3166-1 alpha-2 country codes (`PT`, `US`) and 3-letter ISO 4217 currency codes (`EUR`, `USD`).
* **Forward slashes in Windows paths:** Always use `/` in `pii.rules_file` inside YAML so backslashes are not parsed as escape characters.
* **No secrets in `user_settings.yaml`:** Only `source`, `pii`, `banks`, and stricter `limits` are allowed (`USER_KEYS` in `settings.py`).

---

## 4. Custom PII Exclusion Rules (`pii_rules.user.yaml`)

Create `pii_rules.user.yaml` outside the repository and link it via `pii.rules_file`:

```yaml
schema_version: 1

word_list:
  - id: USR-PERSON-NAMES
    category: PERSON_NAME
    action: redact
    whole_word: true
    words:
      - "Full Name"
      - "Family Member"

  - id: USR-ADDRESS-PARTS
    category: ADDRESS_PART
    action: redact
    whole_word: true
    words:
      - "Street Name"
      - "City Name"

regex:
  - id: USR-CUSTOM-REFS
    category: ACCOUNT_LIKE
    action: redact
    pattern: '\b(?:CTR|CONTRATO|REF)\s*[:#-]?\s*\d{6,12}\b'
    flags:
      - IGNORECASE
```

* Every rule `id` must match `^USR-[A-Z0-9_-]{1,40}$`.
* Run `bse settings validate --env dev` and confirm `user_rules` is greater than `0` before ingesting real statements.

---

## 5. Zero-Plaintext Secret Storage (Windows Credential Manager + KeePassXC)

Instead of leaving `dev.env` on disk in plaintext:

1. **Store runtime dev keys in OS vault:** Save `BSE_HMAC_KEY_ID`, `BSE_HMAC_KEY`, and `BSE_AUDIT_KEY` in **Windows Credential Manager** (`cmdkey /generic:<NAME> /user:bse /pass:<VALUE>`) and delete `dev.env` from disk.
2. **Load per-terminal on demand:** Load secrets only into the active terminal session (for example, via a `Use-BseKeys` PowerShell function invoked from `.venv\Scripts\Activate.ps1`, paired with `Clear-BseKeys` inside `deactivate`).
3. **Cross-machine encrypted backup:** Store `user_settings.yaml`, `pii_rules.user.yaml`, `Use-BseKeys.ps1`, and the three key values inside an encrypted **KeePassXC** (`.kdbx`) database rather than unencrypted cloud folders or Git repositories.
