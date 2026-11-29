---
id: P-001
date: 2026-11-27
project: Agents / bank-statement-etl
status: active
amended: 2026-11-27 (constraints: audit row 8; PII clarification: audit row 11; currency and region: audit row 15)
---

# P-001: Extract agent task (verbatim)

> As a Agentic AI developer , TASK : I need to develop an agent which works like an ETL application performing the Extract step.
> OUTCOME
> Data table locally , in local database only for development. Should be configured to move to other areas like Dev , Testing , Staging , production.
>
> cONTEXT  Using the attached file as a template. Extract rows from the header (Row 9) to all the rows which have data. Use the same column headings. This is a bank statement .  the rows above 9  row pertain to the statement dates and starting amounts. Store all PII data as a one-way hash  .
>
> CONTRAINTS
> Use production ready templates with security as the main concern . Try to minimize the use of AI tokens to do the work in all environments as this is a mock project

## Amendments (user text, verbatim)

**A-1 (from P-003), clarification of PII handling:**
> Description need not be hashed. But the contents should be examined for general PII data including other application specific or user specified words or patterns included in configuration file.

**A-2 (from P-004), source document settings:**
> Add changes in application to take into consideration the source document currency and region . This  should be user configurable under user settings  . Current template is Euro currency and Portugal region

## Attachment
- `Sample_Montepio_csv.xlsx` (template; not copied here because it contains PII)
