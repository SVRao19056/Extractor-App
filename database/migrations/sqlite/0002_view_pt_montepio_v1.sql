-- 0002: static view exposing the source headings of the shipped profile (no dynamic DDL, ADR-10).
-- IMPORTÂNCIA and SALDO CONTABILÍSTICO are in minor units (cents). See decision D-01.
CREATE VIEW v_transaction_pt_montepio_v1 AS
SELECT statement_id,
       movement_date        AS "DATA MOV.",
       value_date           AS "DATA VALOR",
       description          AS "DESCRIÇÃO",
       amount_minor         AS "IMPORTÂNCIA",
       ledger_balance_minor AS "SALDO CONTABILÍSTICO"
FROM statement_transaction;
