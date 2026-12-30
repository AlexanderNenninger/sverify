# sverify-snowflake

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


# `sverify_snowflake`

sverify's Snowflake engine: Snowflake's profile, its checker, its SQL writer (`sverify_snowflake.dialect`), the front-end that reads its SQL (`sverify_snowflake.sql`) and the runner on a Snowflake connection (`sverify_snowflake.engine`), registered as the [EnginePlugin](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin) `PROFILE` under the entry-point group `sverify.engines`.

The checker is `substrait-check-snowflake`, sverify's checker over the built-in profiles and `Engine.snowflake`, built into the wheel by `hatch_build.py`. With it, `semantics="snowflake"` is verifiable. The proof is `Engine.snowflake_sound` over the generated lowering `Lowering.snowflake`. sverify's Snowflake writer does not read that lowering until \#2979, so the SQL a run executes is checked by tests alone.

`$SVERIFY_SNOWFLAKE_CHECKER` overrides the checker. In a checkout without a build of the package, the lake build next to it (`.lake/build/bin/`) serves. With neither, the plugin names no checker and sverify proves nothing under `semantics="snowflake"`.


## `ASSUMES`

``` python
ASSUMES
```

What the front-end assumes (`sverify_snowflake.sql`), which a run on a session checks (`snowflakeSettings` in `Tables.lean`). No session shows a collation: a database, a schema, a table or a column may have one, and with it text compares otherwise.


## `PROFILE`

``` python
PROFILE
```

Snowflake's plugin: its profile, its SQL writer (`sverify_snowflake.dialect`), its SQL front-end (`FRONT_END`) and its runner. Snowflake keeps no pipeline state, so it names no store and a refresh on it is refused by name. [to_sql](../reference/sql.to_sql.md#sverify.sql.to_sql) reads [context_native](../reference/sql.Dialect.md#sverify.sql.Dialect.context_native) from the dialect, which leaves it empty: a plan that reads the context is refused there (ruling 395), as Snowflake's functions are not stated never to be NULL (ruling 391, M5).


## `TRANSLATION`

``` python
TRANSLATION
```

What a route through this profile rests on, as its line names it.


## [checker](../reference/engines.Profile.md#sverify.engines.Profile.checker)

``` python
checker() -> Path | None
```

The Snowflake checker: `$SVERIFY_SNOWFLAKE_CHECKER`, else the wheel's, else a checkout's lake build; None where there is none.


# `sverify_snowflake.dialect`

Snowflake SQL with the Lean model's semantics.

Every hook either emits SQL whose result Snowflake's documentation pins down to the Lean value, or raises [Unsupported](../reference/sql.Unsupported.md#sverify.sql.Unsupported); where only the data can tell (an i64 overflow, two float zeros compared), the SQL raises at run time instead of returning a different answer. The divergences, with the documentation they rest on:

- **Integers** are `NUMBER(38,0)` (`BIGINT` is an alias). Arithmetic on two i64 values is exact (\|a·b\| \< 2¹²⁶ \< 10³⁸), so each result is checked against the i64 range and an overflow raises, as on the other engines.
- **Integer division**: `/` returns a decimal rounded to 6 places, not a truncated integer, so truncating it can be off by one. `MOD` has the sign of the dividend (truncating, as `Int.tmod`), and `a - MOD(a, b)` divides exactly. `CAST(x AS NUMBER)` of a float rounds, so it is `TRUNC(x)` cast, after NaN, ±inf and values outside 64 bits raise.
- **NULL order** defaults to the session's `DEFAULT_NULL_ORDERING`; the sort keys always say `NULLS FIRST`/`NULLS LAST`.
- **Three-valued logic**: `AND`/`OR`/`NOT` are Kleene, as in Lean. There is no `IS TRUE`, so it is `COALESCE(x, FALSE)`.
- **Floats** are IEEE doubles; all NaNs are equal and NaN is above `'inf'` (documented), as in the model, which has one NaN. Values stay raw (D31, \#1461). Snowflake's sorts and partitions tell -0.0 from 0.0, so a double is written there with one zero ([canon_key](../reference/sql.Dialect.md#sverify.sql.Dialect.canon_key)); its groups and joins don't.
- **Timestamps** are `TIMESTAMP_NTZ(6)`: wall-clock microseconds like Lean. Plain `TIMESTAMP` follows `TIMESTAMP_TYPE_MAPPING` and defaults to nanoseconds; `LTZ` would depend on the session time zone. There is no interval type (only constants added to a timestamp), so an interval is a NUMBER of microseconds, as in Lean: `DATEADD(MICROSECOND, …)` adds one to a timestamp and `DATEDIFF(MICROSECOND, …)` (exact for microsecond timestamps) subtracts two. A result column cannot be an interval.
- **Strings**: a backslash is an escape character in a quoted literal, so it is doubled. Without a collation, strings compare by UTF-8 bytes, which is Lean's code point order; `LENGTH`, `POSITION` and `SUBSTR` count characters; `POSITION('' IN s)` is 1, which is not documented. Regular expressions are POSIX extended with Perl's `\d`, `\w` and `\s` (black boxes in Lean); a search is `REGEXP_COUNT(s, p) > 0`, where `REGEXP_LIKE` would match the whole string and `REGEXP_INSTR` of the empty string is 0 even for a pattern that matches it (Snowflake differs here). `SUBSTR` wraps positions and lengths at 32 bits, so they are clamped below 2^31 and raise from 2^32 on. `UPPER`, `LOWER` and patterns with `\d`, `\w` or `\s` raise on non-ASCII text, where Snowflake's tables need not be Rust's (#70).
- **Dates**: `DAYOFWEEK`, `WEEK` and `DATE_TRUNC('WEEK')` depend on the session's `WEEK_START` and `WEEK_OF_YEAR_POLICY`, so the SQL uses the ISO forms (`DAYOFWEEKISO`, `WEEKISO`) and truncates to Monday itself. There is no sub-minute millisecond part: it is `SECOND` and `NANOSECOND` combined. `TIMESTAMP_NTZ` holds years 0 to 302024, so the writer raises outside the portable profile's timestamps, 0001-01-01 to 9999-12-31, before [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part) (D32). `DATEADD(MONTH, …)` clamps to the end of a shorter month, as `Time.addMonths` does.
- **Windows**: `LAG`/`LEAD` take the default when the offset leaves the partition, as in Lean; `ORDER BY` is required. Tables have no row order (no `rowid`), so nothing can stand for Lean's list order, which `to_sql(..., rows="sequence")` asks for: [row_ordinal](../reference/sql.Dialect.md#sverify.sql.Dialect.row_ordinal) is refused. Under the default `rows="multiset"` ties and the rows of a FETCH are open, as `Rel.Allowed` leaves them, and the plan runs.
- **Modulus of doubles**: `MOD` computes `a - b * TRUNC(a / b)` in doubles, which differs from C's `fmod` for large quotients, so it is refused.
- **Aggregates**: `VAR_*` and `STDDEV_*` of doubles use a formula that cancels catastrophically on values far from their mean, so the writer shifts each value by its group's mean first (#1023); a `DISTINCT` one has no such shift yet and is refused.
- **Identifiers** fold to upper case unless quoted; every one is quoted.

`sverify_snowflake`'s profile states the versions these hold for.


## `SNOWFLAKE`

``` python
SNOWFLAKE: Dialect
```

The Snowflake SQL dialect [Node.to_sql](../reference/Node.to_sql.md#sverify.Node.to_sql) and [Report.to_sql](../reference/Report.to_sql.md#sverify.Report.to_sql) write.
