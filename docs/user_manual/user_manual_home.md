# User Manual — Setup & Execution Order

Follow the steps below in order when setting up a new environment, onboarding a bank account, or running statement extraction and reporting.

---

## Order of Execution

| Step | Stage | Guide | Summary |
| :--- | :--- | :--- | :--- |
| **1** | **Configure Settings & Secrets** | [User Settings & Secret Storage](user-settings-recommendations.md) | Create an external folder outside the repo, configure `user_settings.yaml` and `pii_rules.user.yaml`, store `BSE_*` keys in your OS vault, and run `bse settings validate`. |
| **2** | **Verify Security & Environment** | [Deployment Checklist](../deployment_checklist.md) | Run `bse db migrate`, verify audit chain integrity (`bse audit verify`), and confirm folder permissions before handling live statements. |
| **3** | **Onboard Bank Accounts** | [Core CLI & Workflow Manual](user-manual.md) | Register each bank account (`bse bank onboard` / `bse bank enrol`) using a sample `.xlsx` statement so its account hash and layout profile are verified. |
| **4** | **Extract Statements & Update Budget** | [Core CLI & Workflow Manual](user-manual.md) | Load bank statements (`bse extract` or `bse watch`), resolve unmatched vendors (`mapping import`), and maintain budget items (`budget apply`). |
| **5** | **Generate & Verify Reports** | [Core CLI & Workflow Manual](user-manual.md) | Generate reconciled Excel reports (`bse report generate`) and verify totals (`bse report verify`). |

---

## Reference Documentation

| Document | Purpose |
| :--- | :--- |
| [Security Policy](../security_policy.md) | Keyed hashing, dependency rules, and PII redaction invariants |
| [Identity Security](../identity_security.md) | Authentication, MFA enrollment, and audit trail standards |
| [Memory Safety](../memory_safety.md) | Resource lifecycle rules, leak regression tests, and CI quality gates |
