# P-070: Bank onboarding

_Recorded on 2026-12-28._

> Enhancement: create a bank onboarding workflow for registering a bank, persisted in a user settings table, as a foundation for validating new statements in addition to the .toml settings. A new mapping is required from description to vendor and categories. Inspect the PII section of the .toml file for changes needed for banks in other regions such as the US or India. Code should be region agnostic and adjust to the region registered with each bank. The task is complete when a statement from each bank is imported into the database.
