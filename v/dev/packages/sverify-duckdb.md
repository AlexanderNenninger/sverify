# sverify-duckdb

<style>
main table, main .gd-table-scroll > table {
  table-layout: fixed; width: 100% !important; min-width: 0; font-size: 0.85rem;
}
main table th, main table td {
  overflow-wrap: anywhere; white-space: normal; vertical-align: top;
}
main table code { white-space: normal; }
main :not(pre) > code { font-size: 0.875em !important; line-height: inherit; }
main section.level2 {
  border-top: 1px solid var(--bs-border-color, #dee2e6);
  margin-top: 2.25rem; padding-top: 0.75rem;
}
</style>


# `sverify_duckdb`

sverify's DuckDB engine (#1189): its SQL dialect (`sverify_duckdb.dialect`, `DUCKDB`), its runner on the process's database (`sverify_duckdb.engine`), the lowering, whose entries are proved against a model of DuckDB's functions, and the table store (`DuckDBStore`), registered as the [EnginePlugin](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin) `PLUGIN` under the entry-point group `sverify.engines`.

DuckDB's settings (duckdb-exec-settings): sverify runs each plan on a cursor of its own on the process's database (`sverify_duckdb.engine`), so a session's `SET` on another cursor leaves it alone; `SET GLOBAL` reaches it, and that is what the check sees. Not checked, since no choice depends on them: display settings, threads (the order of a double `SUM`, `sum_order`, which every route allows within the plan's bound), and `TimeZone` and `Calendar`, which the written SQL never reads: an instant (a UTC-zoned timestamp, \#1725) is only compared, ordered, grouped and aggregated, which are zone-free (duckdb-time-zones), and its conversions, and in SQL its calendar functions, are refused (the Ibis producer writes a calendar function over the UTC wall clock, D69). `dialect_compatibility_mode` and `regex_match_operator_semantics` wait on a check of DuckDB's source.


## `PLUGIN`

``` python
PLUGIN
```

DuckDB's plugin, registered under the entry-point group `sverify.engines`.


## `SETTINGS`

``` python
SETTINGS: tuple[Setting, ...]
```

The settings DuckDB's profile assumes.


## `WeightedSQL`

``` python
class WeightedSQL
```

The nine operations of a [sverify.engines.Store](../reference/engines.Store.md#sverify.engines.Store) that group rows or match whole rows, over Arrow tables, in DuckDB's SQL in this process, [row_count](../reference/engines.Store.md#sverify.engines.Store.row_count) for a table DuckDB holds or reads itself, and what a store of DuckDB says of its memory, a table's digest and a [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where). DuckDB's store takes them, and Polars's and Spark's until they implement them natively (C-3). A store of another engine takes them too, and then needs `sverify-duckdb[run]`: name it before the base class, `class MyStore(WeightedSQL, Store[MyHandle])`.


# `sverify_duckdb.dialect`

The DuckDB dialect.

DuckDB already raises on BIGINT overflow (`+`, `-`, `*` and negation), divides doubles by IEEE 754 rules, has `isnan`, and numbers a table's rows in insertion order with `rowid`. Its `=` and `<` on doubles are the model's: NaN equals itself and is largest, and -0.0 equals 0.0 (D31 keeps the values raw). Its `//` truncates BIGINTs (and is plain `/` on doubles), so integer division is built from `%`, which truncates, and is exact whichever way `//` rounds; [error()](../reference/types.Issue.md#sverify.types.Issue.error) raises where the portable semantics does.

Strings: `length`, `strpos` and [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) count code points (DuckDB has `*_grapheme` variants for grapheme clusters), and strings compare bytewise without a collation. `LIKE` has no escape character by default, so the SQL names one. Regular expressions are RE2's, Polars's Rust's: they agree on the simple patterns of `Text.simpleRegex`, but `\d`, `\w` and `\s` are ASCII-only in RE2. [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper)/[lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) map case with utf8proc (black boxes in Lean; `'ß'` stays one character, where Rust's `to_uppercase` writes `'SS'`). So the SQL raises on non-ASCII text, where the engines would differ (#70).

Where DuckDB computes a function differently from the portable semantics (doubles' NaN and ±inf, the elementary functions outside their domains, division and `%` by zero, `MIN % -1`, `<<`, `overflow` = `SILENT` or `SATURATE`), the SQL is the generated lowering's template, proved in Lean ([lowered](../reference/sql.Dialect.md#sverify.sql.Dialect.lowered), `sverify.sql.lowering`, `engines/duckdb/facts/` R15).

Times: [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part)'s parts mean what they do in `Time.lean` (`millisecond` and `microsecond` within the minute, `week` ISO, `dow` from Sunday) on the proleptic calendar with a year 0. DuckDB's timestamps reach beyond the portable profile's (0001-01-01 to 9999-12-31, D32), so the writer raises outside them before [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part), truncation or date arithmetic. Adding months clamps to the end of the month, as `Time.addMonths` does. The timestamp 2⁶³ - 1 µs is DuckDB's `infinity` (and its range starts in 290309 BC), which [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) leaves as it is.


## `DUCKDB`

``` python
DUCKDB: Dialect
```

The DuckDB dialect [Node.to_sql](../reference/Node.to_sql.md#sverify.Node.to_sql) and [Report.to_sql](../reference/Report.to_sql.md#sverify.Report.to_sql) write.
