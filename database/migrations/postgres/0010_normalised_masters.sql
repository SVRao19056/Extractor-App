-- Category masters are filled only by an import; computed values are not stored.
ALTER TABLE major_category ADD COLUMN shared_multiplier DOUBLE PRECISION;
DELETE FROM major_category;
CREATE TABLE category_map (
  minor_key         TEXT PRIMARY KEY,
  minor_name        TEXT NOT NULL,
  major_name        TEXT NOT NULL,
  payment_frequency TEXT
);
CREATE TABLE budget_plan (plan TEXT PRIMARY KEY, sort_order INTEGER NOT NULL, usd_per_eur DOUBLE PRECISION);
CREATE TABLE supplement_item (
  plan TEXT NOT NULL, line_no INTEGER NOT NULL, name TEXT NOT NULL,
  tablet_count DOUBLE PRECISION, total_cost DOUBLE PRECISION, daily_dosage DOUBLE PRECISION,
  PRIMARY KEY (plan, line_no)
);
CREATE TABLE vendor_rule (line_no INTEGER PRIMARY KEY, pattern TEXT NOT NULL, vendor_name TEXT, category TEXT);
CREATE TABLE share_exclusion (category TEXT PRIMARY KEY);

CREATE TABLE period_adjustment (
  adjustment_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  row_no        INTEGER NOT NULL,
  period_end    TEXT NOT NULL,
  description   TEXT NOT NULL,
  amount_minor  BIGINT NOT NULL
);
INSERT INTO period_adjustment (row_no, period_end, description, amount_minor)
SELECT row_no, movement_date, description, amount_minor FROM budget_transaction WHERE source='ADJUSTMENT';
DROP TABLE budget_transaction;
DROP TABLE category_budget;
DROP TABLE exchange_rate;
DROP TABLE income_deposited;
CREATE VIEW income_deposited AS
SELECT transaction_id, movement_date, description, amount_minor FROM statement_transaction WHERE amount_minor > 0;
ALTER TABLE budget_item ADD COLUMN plan TEXT NOT NULL DEFAULT '';
ALTER TABLE budget_item DROP CONSTRAINT IF EXISTS budget_item_description_major_category_minor_category_key;
ALTER TABLE budget_item ADD CONSTRAINT budget_item_plan_key UNIQUE (plan, description, major_category, minor_category);

-- Hand-set shared values start empty; 'bse budget categories change' can set them.
UPDATE budget_category SET shared_budget_minor = 0;
