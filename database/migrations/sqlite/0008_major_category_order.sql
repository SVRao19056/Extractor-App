-- Column order for the Category Expense Breakdown on the period tab.
ALTER TABLE major_category ADD COLUMN sort_order INTEGER;
INSERT INTO major_category (name, sort_order) VALUES
('Utility',1),('Mortgage',2),('Health',3),('Transport',4),('Grocery',5),('Tax',6),('Household',7),
('Discretionary Expenditure',8),('Restaurant',9)
ON CONFLICT (name) DO UPDATE SET sort_order = excluded.sort_order;
