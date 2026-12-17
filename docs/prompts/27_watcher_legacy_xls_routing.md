# P-027: Watcher legacy XLS routing

Failures should move to another folder and inbox processing should continue. Legacy `.xls`
files were silently ignored by the watcher instead of being evaluated and routed. Update the
watcher to consider `.xls` candidates, classify unsupported format through the normal pipeline,
and route terminal failures without stopping subsequent processing.
