-- 0002: static view exposing source headings of the shipped profile (minor units). UNTESTED.
CREATE VIEW v_transaction_pt_montepio_v1 AS
SELECT statement_id,
       movement_date        AS "DATA MOV.",
       value_date           AS "DATA VALOR",
       description          AS "DESCRIÇÃO",
       amount_minor         AS "IMPORTÂNCIA",
       ledger_balance_minor AS "SALDO CONTABILÍSTICO"
FROM statement_transaction;
