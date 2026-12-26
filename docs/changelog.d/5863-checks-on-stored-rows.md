### A batch can't break a checked postcondition together with stored rows

With `on_unproved="check"`, a refresh checked `sv.rows_per` and
`sv.non_overlapping` on the rows of a batch alone. A batch that broke one
together with stored rows was stored and reported as checked, and the next
restart raised `PostconditionError`. A deleted parent did the same to
`sv.references`. Such a batch now raises, and the refresh writes nothing
([#5863](https://github.com/AlexanderNenninger/sverify/issues/5863)).

- A batch may bring a child and its parent together. `sv.references` refused
  that before.
- `sv.unique` is checked on the stored rows with an inserted key and no longer
  on the whole table: a batch of 100 rows over a million takes 23 ms in place of 52 on
  DuckDB, and 29 in place of 34 on Polars.
- A node over a source with `arrives_within` keeps every time bucket where it
  checks one of these conditions, as it did for `sv.unique`: the check needs the
  stored rows.

A sink that already holds such rows keeps raising at a restart. Correct the rows
in the source, write the node to a new sink, and keep the old table until you
have compared them.
