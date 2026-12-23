-- Money received (statement credits); kept apart from the expense category columns.
CREATE TABLE income_deposited (
  income_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  transaction_id INTEGER,
  movement_date  TEXT NOT NULL,
  description    TEXT NOT NULL,
  category       TEXT,
  amount_minor   INTEGER NOT NULL CHECK (amount_minor > 0)
);
-- Income and sub-group names are not major categories.
DELETE FROM major_category WHERE sort_order IS NULL AND name IN
('Satin Expense','Lucy Expense','Lucy Deposit','Satin Deposit','US Related','Entertainment');
