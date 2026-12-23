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
  adjustment_id INTEGER PRIMARY KEY AUTOINCREMENT,
  row_no        INTEGER NOT NULL,
  period_end    TEXT NOT NULL,
  description   TEXT NOT NULL,
  amount_minor  INTEGER NOT NULL
);
INSERT INTO period_adjustment (row_no, period_end, description, amount_minor)
SELECT row_no, movement_date, description, amount_minor FROM budget_transaction WHERE source='ADJUSTMENT';
DROP TABLE budget_transaction;
DROP TABLE category_budget;
DROP TABLE exchange_rate;
DROP TABLE income_deposited;
CREATE VIEW income_deposited AS
SELECT transaction_id, movement_date, description, amount_minor FROM statement_transaction WHERE amount_minor > 0;

-- The same item may appear in several yearly plans.
DROP VIEW v_budget_item_monthly;
CREATE TABLE budget_item_new (
  plan TEXT NOT NULL DEFAULT '',
  budget_item_id INTEGER PRIMARY KEY AUTOINCREMENT,
  description TEXT NOT NULL,
  major_category TEXT NOT NULL,
  minor_category TEXT NOT NULL,
  payment_frequency TEXT NOT NULL CHECK (payment_frequency IN ('Monthly','Yearly','Bi-Yearly','Quarterly','Weekly')),
  amount_per_frequency_minor INTEGER NOT NULL CHECK (amount_per_frequency_minor >= 0),
  currency_code TEXT NOT NULL CHECK (length(currency_code)=3),
  active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
  UNIQUE (plan, description, major_category, minor_category),
  FOREIGN KEY (major_category, minor_category) REFERENCES budget_category(major_category, minor_category)
);

INSERT INTO budget_item_new (budget_item_id,description,major_category,minor_category,payment_frequency,amount_per_frequency_minor,currency_code,active) SELECT budget_item_id,description,major_category,minor_category,payment_frequency,amount_per_frequency_minor,currency_code,active FROM budget_item;
DROP TABLE budget_item;
ALTER TABLE budget_item_new RENAME TO budget_item;
CREATE VIEW v_budget_item_monthly AS
SELECT budget_item_id, description, major_category, minor_category, payment_frequency,
       amount_per_frequency_minor,
       CASE payment_frequency
         WHEN 'Monthly' THEN amount_per_frequency_minor
         WHEN 'Yearly' THEN amount_per_frequency_minor / 12.0
         WHEN 'Bi-Yearly' THEN amount_per_frequency_minor / 6.0
         WHEN 'Quarterly' THEN amount_per_frequency_minor / 3.0
         WHEN 'Weekly' THEN amount_per_frequency_minor * 52.0 / 12.0
       END AS monthly_amount_minor,
       currency_code
FROM budget_item
WHERE active = 1;


-- Hand-set shared values start empty; 'bse budget categories change' can set them.
UPDATE budget_category SET shared_budget_minor = 0;
