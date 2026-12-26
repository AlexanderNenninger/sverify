### Verified runs on Snowflake go ahead on later versions, with a warning

Snowflake upgrades an account by itself, and until now a verified run was refused on any release the profile wasn't checked on. The profile now covers 10.40.102 up to, but not including, 11.0. On a version in that range that wasn't checked, the run warns with `EngineVersionWarning` and its route names the version. The versions checked and their dates: 10.40.102 (2026-11-05), 10.41.102 (2026-11-19), 10.42.104 (2026-11-21), 10.44.101 (2026-12-08) and 10.44.109 (2026-12-25).

A run also warns, with `EngineSettingsWarning`, where the account has a behaviour change bundle enabled other than 2026_07, or where the role can't read which ones are. A bundle can change what Snowflake computes without a new version.
