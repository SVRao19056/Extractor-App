# P-064: Default transaction source

_Recorded on 2026-12-26. The bank name in the request is omitted._

> Defect: the default source should be the name defined in user_settings.toml (not checked in). The bank name in the source column should be stored as a one-way hash. When only one name is in the names array it is the default. Bank names are hidden in code.
