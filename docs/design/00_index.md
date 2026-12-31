# Bank Statement Extract Agent: Documentation Index

| Item | Value |
|------|-------|
| System | Extract step of an ETL pipeline for bank statements (working name `bse`) |
| Document set version | 0.2.0-design (adds source currency and region settings, PII scan of description) |
| Date | 2026-11-27 |
| Status | Design baseline plus first implementation (`../../application/`, version 0.1.0). Behaviour is verified only where `04_LLD.md` section 11 says so; the PostgreSQL adapter is untested. |
| Source of truth for requirements | `../prompts/` (P-001 to P-004), logged in `../audit_trail/audit_log.md` |

## Purpose of this set
Written so that a human or another agent can review the design for **design flaws and security flaws**, and later check whether flaws were fixed by software updates. For that reason every document uses stable IDs and the set ends with a flaw register and a software version register.

## Documents

| # | File | Contents | Diagrams inside |
|---|------|----------|-----------------|
| 1 | `01_SRS.md` | Software Requirements Specification: what the system must do | Use case, Level-0 DFD |
| 2 | `02_SAD.md` | System Architecture Document: blueprint, environments, security architecture, decision records | Context, trust boundaries, deployment |
| 3 | `03_HLD.md` | High-Level Design: modules, data flow, database design, lifecycle | Component, Level-1 DFD, ER, activity, state machine |
| 4 | `04_LLD.md` | Low-Level Design: classes, algorithms, configuration schemas, DDL, error codes, tests | Class, sequence, database schema |
| 5 | `05_software_versions.md` | Versions of every integrated tool, how they were verified, update policy | none |
| 6 | `06_flaw_and_security_register.md` | Threat model, known design risks, open decisions, template to log flaws fixed later | none |
| — | `../deployment_checklist.md` | Environment configuration and deployment readiness checklist | none |

## ID conventions
`FR-` functional requirement, `NFR-` non-functional, `SEC-` security requirement, `UC-` use case, `ADR-` architecture decision, `RISK-` design or security risk, `D-` open decision, `E-` / `W-` error / warning code, `P-` prompt.

## How to review (suggested order)
1. Read `01_SRS.md` section 3 (requirements) and `06_flaw_and_security_register.md` (known risks and open decisions).
2. Read `02_SAD.md` sections 4 to 6 (security architecture and decisions) and challenge each ADR.
3. Check `03_HLD.md` DFD trust boundaries against `04_LLD.md` hashing and PII scan algorithms.
4. Compare `05_software_versions.md` with what is actually deployed; run the advisory checks listed there.
5. Record every finding in the register in `06_...`, with the version in which it was fixed.

## Diagram format
All diagrams are Mermaid text blocks so they can be diffed and read by agents. Each block was checked with Mermaid CLI 11.16.0 on 2026-11-27 (see `05_software_versions.md`).

## Handling rules for this documentation
- Contains **no personal data and no real statement values**. The template workbook is referenced by name only.
- Examples use invented values.

See also [Categorisation and budget design](categorisation_and_budget.md).

See also [Budget versioning design](budget_versioning.md).

See also [Statement intake design](statement_intake.md).

See also [File intake design](file_intake.md) and the [user manual](../README.md).

See also [Bank onboarding design](bank_onboarding.md).
