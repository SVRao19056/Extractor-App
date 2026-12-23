-- One self-referencing table: a category's parent is another category (any depth); roots have none.
CREATE TABLE category (
  category_id       BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name              TEXT NOT NULL,
  name_key          TEXT NOT NULL UNIQUE,
  parent_id         BIGINT REFERENCES category(category_id),
  sort_order        INTEGER NOT NULL DEFAULT 0
);
INSERT INTO category (name, name_key, sort_order)
SELECT name, lower(name), COALESCE(sort_order, 1000) FROM major_category
WHERE lower(name) IN (SELECT lower(name) FROM major_category GROUP BY lower(name) HAVING COUNT(*) = 1);
INSERT INTO category (name, name_key, parent_id)
SELECT m.minor_name, m.minor_key, p.category_id FROM category_map m
JOIN category p ON p.name = m.major_name
WHERE m.minor_key NOT IN (SELECT name_key FROM category);
-- Which budget amounts are shared. A multiplier of 2 is an equal split; 1 means not shared.
-- An item row overrides its category's default; NULL means the item follows the category.
CREATE TABLE category_sharing (
  category_key TEXT PRIMARY KEY,
  multiplier   DOUBLE PRECISION NOT NULL CHECK (multiplier >= 1)
);
CREATE TABLE item_sharing (
  major_key  TEXT NOT NULL,
  item_key   TEXT NOT NULL,
  multiplier DOUBLE PRECISION CHECK (multiplier >= 1),
  PRIMARY KEY (major_key, item_key)
);
INSERT INTO category_sharing (category_key, multiplier)
SELECT lower(name), shared_multiplier FROM major_category WHERE shared_multiplier >= 1;
DROP TABLE category_map;
DROP TABLE major_category;
