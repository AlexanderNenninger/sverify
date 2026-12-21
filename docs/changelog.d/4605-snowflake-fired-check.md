### Snowflake tells a fired check by the cast error alone

On Snowflake, a run-time check that fires is now recognised only from the error of the failed cast it writes: the cast's type, followed by the quoted check text. A connector error that merely quotes such text, about a value or about the SQL, stays an error rather than holding the node. A check that casts to a date or a timestamp is now recognised too; before, it read as a crash (#4605).
