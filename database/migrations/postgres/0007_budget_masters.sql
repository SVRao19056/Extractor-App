-- Lookup (master) tables. budget_item is the itemised table and stores only the amount per frequency.
CREATE TABLE payment_frequency (name TEXT PRIMARY KEY, periods_per_year INTEGER NOT NULL);
INSERT INTO payment_frequency (name, periods_per_year) VALUES
('Weekly',52),('Monthly',12),('Quarterly',4),('Bi-Yearly',2),('Yearly',1);

CREATE TABLE major_category (name TEXT PRIMARY KEY);
CREATE TABLE minor_category (name TEXT PRIMARY KEY);
CREATE TABLE budget_item_master (description TEXT PRIMARY KEY);
INSERT INTO major_category (name) SELECT DISTINCT major_category FROM budget_item ON CONFLICT DO NOTHING;
INSERT INTO minor_category (name) SELECT DISTINCT minor_category FROM budget_item ON CONFLICT DO NOTHING;
INSERT INTO budget_item_master (description) SELECT DISTINCT description FROM budget_item ON CONFLICT DO NOTHING;

-- US dollars needed per 1 euro (market quote EUR/USD). The model uses the mean of all rows.
CREATE TABLE exchange_rate (
  rate_id     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  usd_per_eur DOUBLE PRECISION NOT NULL CHECK (usd_per_eur > 0),
  source      TEXT NOT NULL
);
