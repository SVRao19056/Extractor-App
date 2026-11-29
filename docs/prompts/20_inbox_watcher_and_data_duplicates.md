---
id: P-020
date: 2026-11-29
project: Agents / bank-statement-etl
status: active
---

# P-020: Add inbox file watcher and data-based duplicate detection (verbatim)

> Can you write a file watcher and persist each run with the name of the import file , outcome (sucess , fallure , no action (sucess) . No of rows added . Every run will then import any new files . The dupicate indication should compare the data in the rows and not only the filename. Explore the moving the import file into a processed folder with" no  action" and error
