# P-062: Budget versioning

_Recorded on 2026-12-26._

> New Feature. As a user I can change the budget: income, line expense item and category breakdown, as CRUD operations. The application needs to create historical reports for a date range given by the user with the budget version active at that time, maintain a version history (possibly stored as a diff), reconstruct the applicable budget and generate the income-expenditure report. The unique version identifier should include the timestamp of the change, grouping all items in the budget-diff table. The model can choose a better design. Document the design.
