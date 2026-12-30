### A row that comes again in a refresh that stops is counted once

A source of your own or `from_files` had given a row before, and gave it again in a refresh whose write stopped. After
the restart, a node with `on_violation="quarantine"` and a unique key went wrong without an error
([#6671](https://github.com/AlexanderNenninger/sverify/issues/6671)):

- The quarantine listed one copy too many.
- If the row had come at least twice before, and another row with the same key came too, the quarantine listed both but
  the sink kept the first one.

Both are right now, and a restart with `audit=True` no longer stops with `AuditError` there. A sink that an earlier
release left with such a row isn't repaired: a refresh with `audit=True` finds it. Then delete the row from the sink, or
write the node to a new sink if the source still has all its rows.
