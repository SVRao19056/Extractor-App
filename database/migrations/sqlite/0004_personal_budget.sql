CREATE TABLE budget_category (
  category_id INTEGER PRIMARY KEY AUTOINCREMENT,
  major_category TEXT NOT NULL,
  minor_category TEXT NOT NULL,
  parent_major_category TEXT,
  payment_frequency TEXT,
  UNIQUE (major_category, minor_category)
);

INSERT OR IGNORE INTO budget_category (major_category, minor_category, parent_major_category, payment_frequency) VALUES
('Utility','Grocery','Grocery','Monthly'),
('Grocery','Grocery','Grocery','Monthly'),
('Mortgage','Electricity','Utility','Yearly'),
('Health','Water
& Sewage','Utility','Bi-Yearly'),
('Transport','Internet
 & Mobile','Utility',NULL),
('Grocery','Natural Gas','Utility',NULL),
('Tax','Home Loan
Repayment','Mortgage',NULL),
('Household','Property Tax
& Insurance','Tax',NULL),
('Discretionary
Expenditure','Health
Insurance','Health',NULL),
('Restaurant','Pharmacy
& Meds','Health',NULL),
('','Doctor','Health',NULL),
('','Public
Transit ','Transport',NULL),
('','Travel','Transport',NULL),
('','Ride Share','Transport',NULL),
('','Cleaners','Household',NULL),
('','Apartment
Maintenance ','Household',NULL),
('','Suplements','Health',NULL),
('','Income
Tax','Tax',NULL),
('','Dental
Vision','Health',NULL),
('','Entertainment','Discretionary
Expenditure',NULL),
('','Household
Items','Household',NULL),
('','Tello','Utility',NULL),
('','Subscriptions ','Discretionary
Expenditure',NULL),
('','Restaurant','Restaurant',NULL);

CREATE TABLE budget_item (
  budget_item_id INTEGER PRIMARY KEY AUTOINCREMENT,
  description TEXT NOT NULL,
  major_category TEXT NOT NULL,
  minor_category TEXT NOT NULL,
  payment_frequency TEXT NOT NULL CHECK (payment_frequency IN ('Monthly','Yearly','Bi-Yearly','Quarterly','Weekly')),
  amount_per_frequency_minor INTEGER NOT NULL CHECK (amount_per_frequency_minor >= 0),
  currency_code TEXT NOT NULL CHECK (length(currency_code)=3),
  active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
  UNIQUE (description, major_category, minor_category),
  FOREIGN KEY (major_category, minor_category) REFERENCES budget_category(major_category, minor_category)
);

CREATE TABLE budget_income (
  budget_income_id INTEGER PRIMARY KEY AUTOINCREMENT,
  description TEXT NOT NULL,
  amount_minor INTEGER NOT NULL CHECK (amount_minor >= 0),
  currency_code TEXT NOT NULL CHECK (length(currency_code)=3),
  active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
  UNIQUE (description, currency_code)
);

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
