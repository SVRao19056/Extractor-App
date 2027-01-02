# Prompts

One file per user prompt, numbered in order (`NN_short_name.md`), stored verbatim.
Never edit a saved prompt on our own; add a new file instead. The one exception is an amendment the user asks for (e.g. P-001 constraints): record it in the file's `amended` front-matter and log it in `../audit_trail/audit_log.md`.
Do not paste PII or raw statement data into prompts. Reference the attachment by name only.

| ID | File | Summary |
|----|------|---------|
| P-001 | 01_extract_agent_task.md | Build the Extract step of a bank-statement ETL into a local DB |
| P-002 | 02_save_prompts_and_audit_trail.md | Store prompts and maintain an audit trail |
| P-003 | 03_pii_scan_and_documentation_set.md | Scan description for PII (config-driven); create SAD, HLD, LLD, SRS and diagrams |
| P-004 | 04_currency_and_region_settings.md | Make source currency and region a user setting (template: EUR, Portugal) |
| P-005 | 05_overview_presentation.md | PowerPoint with purpose, prompt assessment, artifact table, risk register |
| P-006 | 06_sales_pitch_pages.md | Up to 3 sales pitch pages for VP-level audience (sales, audience, cost) |
| P-007 | 07_improve_overview_presentation.md | Add Product Owner introduction page, subject on summary page, applet and budgeting app vision |
| P-008 | 08_security_focus_and_review_documentation.md | Highlight security from inception (app, PII, anti-hacking) and per-app review documentation |
| P-009 | 09_google_drive_export_and_talking_points.md | Export deck to Google Drive with presenter-only talking points |
| P-010 | 10_github_repository_and_dev_scripts.md | Create GitHub repo, separate UI, application and database folders, local test scripts |
| P-011 | 11_setup_github_connector.md | Set up a GitHub connector |
| P-012 | 12_github_oauth_app_details.md | Details for the GitHub OAuth app registration |
| P-013 | 13_github_app_instead_of_oauth_app.md | Use a GitHub App instead of an OAuth app |
| P-014 | 14_push_code_and_artifacts_to_repo.md | Push all code and project artifacts to the repository |
| P-015 | 15_download_all_latest_files.md | Provide all latest project files to download |
| P-016 | 16_fix_helpers_import_and_sync_with_github.md | Sync with GitHub repo; fix Pylance unresolved import in devtool.py |
| P-017 | 17_document_test_fixture_fixes.md | Record the test fixes and their rationale in the audit trail |
| P-018 | 18_commit_and_audit_linkage_convention.md | Document commit and audit-trail linkage conventions for this and future projects |
| P-019 | 19_force_redact_description_pii.md | Always mask detected PII in transaction descriptions |
| P-020 | 20_inbox_watcher_and_data_duplicates.md | Watch inbox files, persist outcomes and compare transaction data for duplicates |
| P-021 | 21_configurable_watcher_frequency_and_deployment.md | Configure watcher polling by environment and document deployment settings |
| P-022 | 22_false_positive_trip_identifier.md | Avoid redacting a slash-delimited merchant trip identifier as account-like PII |
| P-023 | 23_deployment_approval_governance.md | Require peer, manager and additional approval levels, with availability and departed-manager controls |
| P-024 | 24_user_pii_rules_guide.md | Add supported categories and a user guide for creating PII rules with pseudodata |
| P-025 | 25_identity_mfa_security_feature.md | Implement configurable identity registration, MFA, IP-derived profile confirmation, bounded sessions, sensitive-operation reauthentication and 95% identity tests |
| P-026 | 26_identity_error_codes_retries.md | Add segment-specific identity error codes, safe descriptions and bounded retries for recoverable failures |
| P-027 | 27_watcher_legacy_xls_routing.md | Route legacy XLS inbox entries as format failures instead of silently ignoring them |
| P-028 | 28_terminal_routing_original_filenames.md | Preserve original filenames in processed/error routing with `.processed` and `.error` suffixes |
| P-029 | 29_temporary_identity_development_ui.md | Add and document a loopback-only bare-bones identity registration UI |
| P-030 | 30_review_history_and_implement.md | Review chat history and implement requested changes |
| P-031 | 31_enhance_unit_tests.md | Enhance unit tests and validate after changes |
| P-032 | 32_reach_95_percent_coverage.md | Add tests toward 95% coverage |
| P-033 | 33_testability_threshold.md | Determine whether a testable-code threshold was reached |
| P-034 | 34_promote_changes.md | Promote the completed working changes |
| P-035 | 35_monthly_transaction_budget_report.md | Change requirements for a Google Sheets/Google Drive monthly transaction budget report based on the attached workbook sample |
| P-036 | 36_budget_maintenance.md | Maintain budget items and income using persisted categories; support add/change/delete |
| P-037 | 37_vendor_master_and_transaction_table.md | Vendor/category master, unmatched round trip, transaction table, category breakdown |
| P-038 | 38_budget_model_and_shared_budget.md | Budget master tables, shared-budget rule, currency conversion, itemised budget |
| P-039 | 39_breakdown_columns_from_master.md | Breakdown columns from the major category master |
| P-040 | 40_rollup_income_and_instructions.md | Minor-to-major rollup, Income Deposited, instructions for a VS Code model |
| P-041 | 41_categories_from_budget_workbook.md | Categories from the budget workbook; no computed values persisted |
| P-042 | 42_dynamic_summary_and_crud.md | Data-driven summary and category CRUD, ready for a UI |
| P-043 | 43_category_tree.md | Categories as a tree of any depth |
| P-044 | 44_rules_and_shared_items_logic.md | Describe logic for keyword rules and shared items before implementation |
| P-045 | 45_implement_rules_and_sharing.md | Implement keyword rules and shared items; update design docs |
| P-046 | 46_report_defects_and_collapsed_budget.md | Missing month and zero totals; majors only with collapsible minors |
| P-047 | 47_period_heading.md | Dynamic period heading and single spend row |
| P-048 | 48_audit_log_and_docs.md | Audit log for all changes to date; update documentation |
| P-049 | 49_integration_tests.md | Add integration tests and Selenium browser tests |
| P-050 | 50_verify_report_totals.md | Reconcile report totals with its own transaction rows |
| P-051 | 51_automatic_verification.md | Run report verification automatically before reporting success |
| P-052 | 52_fix_test_error.md | Fix test error caused by an out-of-date file in an update |
| P-053 | 53_commit_summary_and_history.md | Commit summary, audit backfill, commit message format |
| P-054 | 54_commit_platform_and_model.md | Platform, model and version in autonomous commit messages |
| P-055 | 55_pull_request_delivery.md | Deliver updates through branches and pull requests |
| P-056 | 56_database_backup.md | Back up the database before data or schema changes |
| P-057 | 57_improve_test_coverage.md | Improve unit tests and integration test coverage, following AGENTS.md and docs conventions |
| P-058 | 58_comment_tests.md | Add comments describing what each test verifies across all test files |
| P-059 | 59_feature_enhancements_readme.md | Record feature enhancements by proposer and agent |
| P-060 | 60_release_records.md | Release records, labels and collated release report |
| P-061 | 61_backups_redaction_cleanup.md | Backup limit, post-merge backup, masking fix, cleanup |
| P-062 | 62_budget_versioning.md | Budget version history and historical reports |
| P-063 | 63_conversion_ranges_columns.md | Remove columns F to H from the report's Conversion Ranges |
| P-064 | 64_default_source.md | Default transaction source from user settings |
| P-065 | 65_bank_prompt.md | Ask for the bank name when a statement is loaded |
| P-066 | 66_bank_folders_and_checks.md | Bank folders, statement verification and intake limits |
| P-067 | 67_hashing_security_policy.md | Hashing security policy, enforcement and dependency lock |
| P-068 | 68_per_bank_settings_and_manual.md | Per-bank settings, update folders and user manual |
| P-069 | 69_step_by_step_manual.md | Step-by-step user manual |
| P-070 | 70_bank_onboarding.md | Bank onboarding, per-bank mapping and other regions |
| P-071 | 71_yaml_and_account_profiles.md | YAML configuration and bank-account profiles |

| P-072 | 72_security_review_and_sql_identifier_guard.md | Security review and SQL identifier guard |
| P-073 | 73_backup_timestamp_collision_fix.md | Backup timestamp collision fix |
| P-074 | 74_csprng_retry_jitter.md | CSPRNG retry jitter |
| P-075 | 75_security_invariants_and_agent_rules.md | Security invariants and agent rules |
| P-076 | 76_user_manual_and_backup_sequence.md | User manual organization, agent rules, and monotonic backup sequence |
| P-077 | 77_audit_and_prompt_documentation.md | Audit and prompt documentation |
| P-078 | 78_identity_stage1_provider_architecture.md | Identity Stage 1 provider architecture and PR #25 review fixes |
| P-079 | 79_pr_only_delivery_and_merge_sequence.md | PR-only delivery and serial merge sequencing |
| P-080 | 80_ruff_high_severity_fix.md | Ruff critical, high, and medium fixes |
| P-081 | 81_ruff_low_severity_fix.md | Ruff low-severity fixes |
| P-082 | 82_offline_network_policy_ai_hardening.md | Offline network policy and AI-hacking defenses |
| P-084 | 84_ruff_clean_ci.md | Repository-wide Ruff remediation and clean CI |
