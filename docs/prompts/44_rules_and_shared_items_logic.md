# P-044: Describe logic for keyword rules and shared items before implementation

_Recorded on 2026-12-23 from the chat. Condensed, not verbatim: names, amounts and file names that identify people or finances are generalised._

> 1. Whenever a transaction description contains the phrase in the Keyword Pattern column, map the category and vendor in the adjacent columns in the Rules tab. Update the documentation in the Docs folder. 2. Maintain the exceptions that require the app to select the Shared Expense column instead of the default monthly total in a separate table. Utilities and Transport are shared equally (shared = 2 x monthly). In Health only one insurance item is shared; the other items keep the default. Persist which individual items are shared and which are not. Describe the logic before implementation.
