### Snowflake checks its version on the connection a verified run uses

A verified run on Snowflake reads the server's `CURRENT_VERSION()` on the
connection it runs on, a caller's or the package's own, and refuses a version
outside the profile's range before it loads a table or runs the query (D70).
Before, the first run of a process skipped the check, since the version is
unknown until a connection opens
([#4276](https://github.com/AlexanderNenninger/sverify/issues/4276)).
`run(..., unverified=True)` still runs without it.

For engine packages: a `Runtime` that sets `verified = True` gets the keyword
`verified` in its `run`, True on a verified run, to check a version it can
read only on its connection.
