ALTER TABLE budget_category ADD COLUMN shared_budget_minor INTEGER NOT NULL DEFAULT 0 CHECK (shared_budget_minor >= 0);

UPDATE budget_category SET shared_budget_minor = 50400
WHERE major_category = 'Utility';
UPDATE budget_category SET shared_budget_minor = 16000
WHERE major_category = 'Transport';
UPDATE budget_category SET shared_budget_minor = 40000
WHERE major_category = 'Grocery';
