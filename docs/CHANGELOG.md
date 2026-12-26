# Changelog

## 0.12.2 (unreleased)

0.12.2 fixes queries that could return or store wrong rows, most of them proved: integers that a cast widens ([#5543](https://github.com/AlexanderNenninger/sverify/issues/5543)), a constant beside a `NULL` ([#5504](https://github.com/AlexanderNenninger/sverify/issues/5504)), computed `float32` values cast to `DOUBLE` ([#5572](https://github.com/AlexanderNenninger/sverify/issues/5572)), lists cast to `DECIMAL(p)[]` ([#5650](https://github.com/AlexanderNenninger/sverify/issues/5650)) and products of decimals in a refresh ([#5678](https://github.com/AlexanderNenninger/sverify/issues/5678)). It also fixes a stop on Polars ([#5672](https://github.com/AlexanderNenninger/sverify/issues/5672)), and warns about a source's `where` that depends on the host's time zone ([#5677](https://github.com/AlexanderNenninger/sverify/issues/5677)). Its plugin interface and its checker protocol are those of 0.12.1. Upgrade the packages of sverify together, since each pins the exact version. The first refresh computes the tables that a fix can have touched again, right ones too, and stops where that could lose rows: read the upgrading page first.

Two groups of known issues close this section. The first holds those that ordinary use can meet, most of which store wrong rows or leave some out. In the second, one matters most: a false condition on a computed decimal column can be proved ([#5685](https://github.com/AlexanderNenninger/sverify/issues/5685)), and the entry says how to avoid it. The known issues of 0.12.1 stay open too, except the three that name #5543, #5572 and #5504; the division named with the first (#5552) stays.

### Arithmetic widened by a cast to BIGINT runs at 64 bits

A sum, difference, product or negation of narrower columns that a cast widens, such as `max(a::BIGINT + b::BIGINT)` over `INTEGER` columns, was proved and then checked against the columns' own width when it ran, in any query that has an aggregate, a window function, `QUALIFY`, `DISTINCT`, `UNION`, `INTERSECT`, `EXCEPT`, `NOT IN` or a scalar subquery with an aggregate anywhere in it ([#5543](https://github.com/AlexanderNenninger/sverify/issues/5543)). On DuckDB and Spark the run stopped with `CAST to a 32-bit integer out of range`. On Polars it could return wrong values without a message: a sum past the narrower type became NULL, so `max`, `min`, `avg`, `count(DISTINCT)`, a group key or a `HAVING` was wrong. In Ibis no cast is needed to meet it, since `(t.a + t.a).max()` widens by itself. 0.10.0 to 0.12.1 do the same. 0.12.2 runs these queries at 64 bits. Arithmetic without a cast still stops past its column's width, as in DuckDB. Division isn't covered: `max(a::BIGINT // b)` still goes wrong for `-2147483648 // -1` ([#5552](https://github.com/AlexanderNenninger/sverify/issues/5552)). One call loses a check: `sverify.engines.run` given a report's `internal_plan`, for Ibis arithmetic on narrow integers under an aggregate, such as `(-t.s).max()` over `int16`. It stopped past the column's width, and now returns the wider value, as it did already without an aggregate. Use `Report.run`, or a node's `internal_plan`, which keep the check ([#5566](https://github.com/AlexanderNenninger/sverify/issues/5566)). The first refresh computes a stored table of such a query again, whichever engine wrote it: the upgrading page says which queries count, and when the refresh stops instead.

## 0.12.1 (2026-12-25)

0.12.1 fixes wrong results, slow checks and Delta tables that 0.12.0 could leave unreadable, and changes nothing else. Its plugin interface (`PLUGIN_API` 19) and its checker protocol are those of 0.12.0, so an engine plugin of your own, built for 0.12.0, keeps working. The packages of sverify itself (`sverify-duckdb`, `sverify-polars`, `sverify-spark`, `sverify-dbt`) pin the exact sverify version: upgrade them together. The cases below are refused or give the right value; the upgrading page says what to change.

On Polars, 0.12.1 can still return wrong values without an error, for arithmetic on integer columns that a cast widens, and in Ibis also without a cast, since Ibis widens integer arithmetic by itself ([#5543](https://github.com/AlexanderNenninger/sverify/issues/5543)). On DuckDB and Spark the same queries stop with an error. The first of the [Known issues](#known-issues) says which queries and gives the way around; 0.12.2 will fix it.

### Two `FLOAT` columns cast to `DOUBLE` were added in single precision on DuckDB

On DuckDB, a proved plan computed `f::DOUBLE + g::DOUBLE` of two `float32` columns in single precision, since 0.10.0: the SQL that sverify wrote had lost the casts, so DuckDB added two `FLOAT`s ([#5538](https://github.com/AlexanderNenninger/sverify/issues/5538)). Values differed from the eighth digit on, and a filter on the sum could return another row: with `f = 0.1` and `g = 0.7`, `f::DOUBLE + g::DOUBLE > 0.8` kept the row, where DuckDB's own result does not. It concerns `+`, `-`, `*` and `/` of two such columns, or of one with itself, also inside `CASE`, `coalesce`, a filter, a window, `sum`, `avg` and `max`, and in Ibis's `.cast("float64")`. A cast column beside a double, an integer column or a constant was right. Spark and Polars computed these right; the SQL for Spark now carries the cast too, with the same values. The SQL keeps the cast now, except around `greatest`, `least`, `any_value` and `arg_max` ([#5572](https://github.com/AlexanderNenninger/sverify/issues/5572), a known issue below). A plan's digest does not change, so a stored table resumes, and rows it already holds keep their old values until the node's next refresh that brings a change. In our tests that refresh corrected the stored rows, for a sum, a filter and a maximum of a product on DuckDB; a node that is updated only by its changes was not tested. To be sure, write the node to a new sink and compare it with the old table, which you keep, since the source may no longer have every row.

### A node whose query gains a timestamp column broke its Delta table

On 0.12.0, a refresh of a node whose changed query gives a table its first column of type `TIMESTAMP` (without a time zone), its first one in nanoseconds, or its first map that holds such a timestamp, or turns a text column into one, stopped with a `DeltaError` ("Table contains TIMESTAMP_NTZ columns but does not have the required 'timestampNtz' feature"), and the table could not be opened afterwards: not by sverify, not with the old query, not by `deltalake` ([#5503](https://github.com/AlexanderNenninger/sverify/issues/5503)). 0.11.0 wrote the same change correctly. It concerns a node on a local Delta table that was created without such a column, where the engine writes the files itself. No data is lost: the files stay, and the versions before the bad commit open with `DeltaTable(path, version=n)`. A timestamp column added to a table that has one already, text turned into a date, and an integer into text were not affected. 0.12.1 writes the table right. It doesn't repair a table that 0.12.0 broke: a refresh with 0.12.1 stops, and its error names the repair, which the upgrading page lists. After a table feature added by hand with `add_feature`, a node of 0.12.0 forgot its record and could lose stored rows over a source that has purged rows; 0.12.1 keeps the record ([#5513](https://github.com/AlexanderNenninger/sverify/issues/5513)). If you stay on 0.12.0, write a node that gains such a column to a new table.

### A refresh no longer breaks a Delta table with column mapping

0.12.0 can leave a local Delta table that nothing can open, neither sverify nor deltalake, if another tool has switched on column mapping for it ([#5526](https://github.com/AlexanderNenninger/sverify/issues/5526)). It happens when a refresh replaces the table's rows: after a change of the node's query, also one that keeps the columns, and with an unchanged query if sverify doesn't know the operation that switched the mapping on. The refresh now stops with a `DeltaError` and leaves the table as it was, as 0.11.0 did. The cases were tested with mappings made by hand, not by Databricks or Spark.

- If the refresh is refused, write the node to a new table. Deltalake can't replace the rows of a table with column mapping.
- If 0.12.0 already broke a table, no rows are lost. Stop everything that writes it, and move the last file of its `_delta_log` folder away. The table opens again.

### SQL that the lift read wrong

The SQL lift now has a list of the clauses and options it reads for each kind of SQL expression, and refuses a query with any other. 0.12.0 ignored an option that nothing looked at, and the query could be proved without it ([#5376](https://github.com/AlexanderNenninger/sverify/issues/5376), [#5377](https://github.com/AlexanderNenninger/sverify/issues/5377)). Queries that may now be refused, or read differently, and what to do:

- A `PIVOT` or `UNPIVOT` directly on a `VALUES` was dropped: `SELECT count(*) AS n FROM (VALUES (1, 2), (1, 3)) v(a, b) UNPIVOT (x FOR k IN (a, b))` gave 2 where DuckDB gives 4. It is refused. For an `UNPIVOT`, put the `VALUES` in a CTE and label the columns, `UNPIVOT (x FOR k IN (a AS 'a', b AS 'b'))`.
- A cast to an `ENUM` written in the query was read as text, so `max`, `ORDER BY` and a comparison used the alphabet's order, and a text outside the values didn't raise. It is refused. A table's own `ENUM` column is still read as text, see Known issues.
- A `ROLLUP`, `CUBE` or `GROUPING SETS` that names one column in two ways, such as `ROLLUP (b, t.b)` or `GROUPING SETS ((b), (t.b))`, is refused: DuckDB counts two grouping columns there, and 0.12.0 read one and proved the plan ([#5338](https://github.com/AlexanderNenninger/sverify/issues/5338)). An expression counts too, also where the two spellings differ only in quotes, as in `ROLLUP (coalesce(s, 'k'), coalesce("s", 'k'))`. Write the column in one way, under one name. This also refuses forms where the rows agreed, such as `ROLLUP (1, b)`, or `ROLLUP (k, b)` with `k` another name of `b` and `b` not selected itself.
- A column in parentheses beside the same column in another grouping set, as in `GROUPING SETS (((a), b), (a))`, counted as a second key, so a proved plan had NULL where DuckDB has the value. Parentheses around a key no longer matter, and `ROLLUP ((a), b)`, refused before, is read ([#5351](https://github.com/AlexanderNenninger/sverify/issues/5351)).
- A column written with quotes in one place and without in another, as in `GROUPING SETS ((a, b), ("a"))`, counted as two columns, with the same wrong NULL. It is one column now, and a plain `GROUP BY "a"` beside `SELECT a`, refused before, is read ([#5382](https://github.com/AlexanderNenninger/sverify/issues/5382)).
- A name in a star's `EXCLUDE`, `EXCEPT` or `REPLACE` that is no column of the star was ignored: `SELECT * EXCLUDE (sssn) FROM t` was proved and kept the column `ssn`. It is refused with the closest column's name, also a name that a list gives twice ([#5408](https://github.com/AlexanderNenninger/sverify/issues/5408)).
- A `PIVOT`, `SUMMARIZE` or `DESCRIBE` in `FROM` is refused with a message, not an `AssertionError` ([#5362](https://github.com/AlexanderNenninger/sverify/issues/5362)). A few calls that DuckDB rejects, such as `ceil(x, 1)` or `string_agg(s, ',', 'z')`, are refused too.

All of these were confirmed on 0.11.0 and 0.12.0.

Over 50,746 test queries, 160 that 0.12.0 read are refused now. The engine rejects 129 of them itself. For 20 of the others 0.12.0 gave wrong rows or no run, and for 11 it gave the right rows by chance, in the forms above. Two more forms that 0.12.0 read are refused: one grouping column written in two ways inside several `GROUPING SETS`, and on Spark a `rank(sum(a)) OVER (…)`, whose sum can overflow there; Spark's `rank` ignores its argument, so write `rank()`. `* RENAME (zz AS y)` stays read, as in 0.12.0.

`sverify.sql_lift` has one new public name, `ignore_argument(node, argument)`, for a dialect's lift to let an argument that its engine ignores pass the guard. `sverify-spark` uses it for the argument of `rank`.

### Column types of a query that keeps no row

Where a precondition or a constant rules every row out, such as `SELECT s FROM t WHERE FALSE`, the run returned each column as BIGINT, whatever its type, on DuckDB, Polars and Spark, and `coalesce(s, i::VARCHAR)` over such a filter was proved and stopped with a `BinderException` ([#5339](https://github.com/AlexanderNenninger/sverify/issues/5339)). The columns keep their types now. No value was wrong, since the result has no rows, but a table created from it had the wrong column types.

### Checking a plan over a wide table takes less time

0.12.0 took longer than 0.11.0 to check some plans over wide named tables, with the same results ([#5420](https://github.com/AlexanderNenninger/sverify/issues/5420), [#5421](https://github.com/AlexanderNenninger/sverify/issues/5421)). The checker built a table's knowledge again at each read of it, and described a node's input again for each column or measure. It does each once now. Whole `verify` calls over 100 columns of mixed types, one process each, no cache, on a 12-core Linux machine with other jobs running; seconds, the fastest run of several:

| Query | 0.11.0 | 0.12.0 | 0.12.1 |
|---|---|---|---|
| `describe()` of integer columns | 3.85 | 74.91 | 3.12 |
| `GROUP BY` with `SUM` and `AVG` of every number | 7.75 | 18.52 | 2.07 |
| arithmetic on every number | 9.23 | 13.95 | 8.60 |
| a cast or `* 2` of every column | 2.76 | 4.82 | 2.62 |
| arithmetic on 10 columns, the rest as they are | 1.46 | 2.13 | 1.54 |
| `row_number` and a filter on it | 0.73 | 1.20 | 0.68 |

Eleven other queries (a filter, a join, `UNION ALL`, renames, `not_null` of each column) take 0.6 to 1.3 seconds in every version, within 5 % of 0.12.0. The verdicts are the same in the three versions.

### A proved join no longer raises on rows it drops

- On DuckDB, a condition in a join's `ON` over the key equality is copied to the other table, so a condition such as `t.i = u.k AND t.i + t.i = 2` could overflow on a row of `u` that meets no row of `t`, although the plan was proved ([#5464](https://github.com/AlexanderNenninger/sverify/issues/5464)). sverify now writes such a condition in a form that DuckDB leaves in place. The proof holds for the SQL sverify writes; your own SQL, run on DuckDB directly, can still raise.
- On Spark, a copied filter on a join key could stop a proved plan with an arithmetic overflow, as in `t JOIN u ON t.i = u.k WHERE t.i + t.i > 1` ([#5151](https://github.com/AlexanderNenninger/sverify/issues/5151)). sverify's own Spark session now leaves out the rule that does this. A session of your own, passed or already running in the process, runs as before, with one `EngineSettingsWarning`: add the rule to its list to be safe from the overflow. From 0.13 sverify refuses a session without it.

### Semi and anti joins run as hash joins on Spark and DuckDB

The SQL written for `EXISTS`, `IN`, and semi and anti joins hid the equality of its keys from the engine, which then compared every pair of rows. TPC-H's q21 at scale 1 took over a minute on DuckDB and now takes 0.4 seconds ([#5244](https://github.com/AlexanderNenninger/sverify/issues/5244)). The rows are the same.

### The same SQL text in every process

`to_sql` of a plan with a window numbered the window's columns (`w0`, `w1`, …) in an order that depended on Python's hash seed, so the same plan gave another text, with the same meaning, in another process ([#5460](https://github.com/AlexanderNenninger/sverify/issues/5460)). It matters where a text is kept or compared: generated SQL in a repository, a cache by query text, a golden test. The text is the same in every process now.

### Known issues

- Arithmetic on integer columns narrower than `BIGINT`, widened with a cast (in Ibis, also by Ibis itself) and then added, subtracted, multiplied or negated, is held to the narrow type in some queries ([#5543](https://github.com/AlexanderNenninger/sverify/issues/5543)). On Polars, sverify then returns wrong results without a message; on DuckDB and Spark it stops with an error. The plan is proved. Both of these must hold. First, the query adds, subtracts, multiplies or negates integer columns narrower than `BIGINT`. In SQL, a cast widens at least one of the columns; one such column is enough, and Ibis's `.cast("int64")` counts. In Ibis no cast is needed, since it widens by itself: `(t.a + t.a).max()` or `(t.qty * t.price).sum()` over `int32` columns meets it, and Polars returned 14 where 4,000,000,000 is right. Second, it has anywhere an aggregate, a `GROUP BY`, a window function, `QUALIFY`, `DISTINCT`, `UNION`, `INTERSECT`, `EXCEPT`, `NOT IN` or a scalar subquery with an aggregate. The wrong or stopped result is one that passes the range of the columns' own type: 2147483647 for `INTEGER`, 32767 for `SMALLINT`, 127 for `TINYINT`. Where none does, the results are right. A plain `SELECT`, `WHERE`, `ORDER BY`, `LIMIT`, `CASE`, `JOIN`, `UNION ALL`, `IN`, `EXISTS`, or arithmetic with a constant alone are not affected, and neither is a column stored as `BIGINT`. Example: `SELECT max(a::BIGINT + b::BIGINT) AS q FROM t` over `INTEGER` columns, on the rows (2000000000, 2000000000) and (7, 3), gives 10 on Polars, not 4000000000. A table made from such a query keeps its values after the fix, since the plan's digest stays: write the way around into the query first, or wait for 0.12.2, and then write the node to a new sink and keep the old table until you have compared them: a new sink written by the same query gets the same wrong values. 0.10.0, 0.11.0 and 0.12.0 behave the same; 0.12.2 will fix it.
  - Take one of the two columns through a decimal: `sum(qty::DECIMAL(18,0)::BIGINT * price::BIGINT)`, or in Ibis `t.qty.cast("decimal(18,0)").cast("int64") * t.price.cast("int64")`. One column only: with both, DuckDB overflows at 18 digits on `*`. This was right in 200 of 200 runs, on DuckDB and Polars with 0.11.0 and 0.12.0 and on Spark with 0.12.0, and the query stays proved. Moving the sum or the casts into a CTE, or Ibis's `mutate` first, does not help.
  - To find out whether a table is affected, count the rows past the narrow range in DuckDB itself, not through sverify, whose count is wrong in the same way: `SELECT count(*) FROM t WHERE qty::BIGINT * price::BIGINT NOT BETWEEN -2147483648 AND 2147483647`. Zero means this expression was right for `INTEGER` columns. Use -32768 and 32767 for `SMALLINT`, and -128 and 127 for `TINYINT`.
  - A division is left: `max(a::BIGINT // b::BIGINT)` over `INTEGER` columns gives 2 without a message on Polars for `-2147483648 // -1`, where DuckDB gives 2147483648 and sverify on DuckDB stops ([#5552](https://github.com/AlexanderNenninger/sverify/issues/5552)).
- On DuckDB, arithmetic between two `greatest`, `least`, `any_value` or `arg_max` of `float32` columns, each cast to `DOUBLE`, is still computed in single precision, and the plan is proved: a filter on it can keep other rows than DuckDB. `max`, `lag`, `CASE`, `coalesce`, a CTE and a join are right. Cast the columns themselves, inside the call: `greatest(f::DOUBLE, g::DOUBLE)`, `any_value(f::DOUBLE)` and `arg_max(f::DOUBLE, d)` are right, where a cast outside them is wrong. 0.12.0 behaves the same ([#5572](https://github.com/AlexanderNenninger/sverify/issues/5572)).
- In SQL, a `CASE … THEN NULL ELSE`, an `if` or a `coalesce(NULL, …)` of a constant, and for a text also a `nullif`, can return the constant as a number, and the plan is proved, where the same select list has a scalar subquery or an `IN (SELECT …)`: `SELECT CASE WHEN a = 1 THEN NULL ELSE '007' END AS c, (SELECT max(a) FROM u) AS k FROM t` gives 7 on DuckDB and Spark. `TRUE` becomes 1 on DuckDB, which stores a `BIGINT` column holding 1, and stops on Spark; a date stops the run on both. Polars refuses it. A text column in place of the constant, a `CASE` without `ELSE` and `greatest` are right. A `NULL` alone beside a subquery comes back as BIGINT, whatever its type. Put the subquery in an inner query, `SELECT CASE WHEN a = 1 THEN NULL ELSE '007' END AS c, k FROM (SELECT *, (SELECT max(a) FROM u) AS k FROM t) q`, or, for a text only, append `|| ''` after the whole expression. A `CAST(… AS VARCHAR)` around the constant or the `NULL` doesn't help. A node with such a query has stored the number, and goes on storing it without a message: change the query first, then write the node to a new sink and keep the old table until you have compared them. 0.11.0 and 0.12.0 behave the same, and 0.12.2 will fix it ([#5504](https://github.com/AlexanderNenninger/sverify/issues/5504)).
- `verify` raises a `ConditionError` on a query that has the largest `BIGINT` as a constant, such as `SELECT 9223372036854775807 + (9223372036854775807 - i) AS c FROM t` ([#5258](https://github.com/AlexanderNenninger/sverify/issues/5258)): the condition it infers is outside `BIGINT` and can't be read back, so there is nothing for you to fix. No wrong result and no false proof. 0.11.0 does the same.

- On Spark, a proved query with a `UNION ALL`, a constant column and an `ORDER BY` can fail with the same internal Spark error as the `FULL JOIN` case of 0.12.0 (`PLAN_VALIDATION_FAILED_RULE_IN_BATCH`), and nothing is written. Set `spark.sql.lightweightPlanChangeValidation` to `false` on the Spark session to run it ([#5296](https://github.com/AlexanderNenninger/sverify/issues/5296)).

The known issues of 0.12.0 remain, except those fixed above (#5464, #5376, #5338, #5351, #5382, #5408, #5339, #5420 and #5421), and #5151, which is fixed on sverify's own Spark session only. These are added or still open:

- A table's own `ENUM` column, and a column declared as `ENUM` in `tables=`, is read as text: `min`, `max`, `ORDER BY` and a comparison of two enums use the alphabetical order, and a text outside the values doesn't raise ([#5377](https://github.com/AlexanderNenninger/sverify/issues/5377)). Rank the text instead, as the 0.12.0 entry says. 0.11.0 and 0.12.0 behave the same.
- A comparison of a `float32` column with a constant like 0.1 in an Ibis expression gives other rows than Ibis on DuckDB, and the plan is proved: Ibis writes the constant as a bare `0.1`, which DuckDB reads as a DECIMAL and compares as FLOAT, and sverify compares at double, where 0.1 as a float32 is a little above 0.1. `t.f <= 0.1`, `t.f == 0.1` and `t.f.isin([0.1])` are true for the float32 value 0.1 in Ibis on DuckDB and false in sverify; `between(0.1, 0.3)` differs at 0.3. Two ways around give different answers: `ibis.literal(0.1, "float32")` gives Ibis's rows (true at 0.1), and `.cast("float64")` on the column gives sverify's, which Ibis then agrees with (false) ([#5483](https://github.com/AlexanderNenninger/sverify/issues/5483)). A SQL query follows DuckDB there.
- On Spark, a run by the engine's name, `report.run(con, "spark")`, sets all of `SPARK_CONF` and `LOCAL_CONF` on a session that the process already has, among them the time zone (UTC), the shuffle partitions (2), `spark.sql.timestampType` (`TIMESTAMP_NTZ`) and `spark.sql.caseSensitive` (true). The one setting it leaves alone is the list of excluded optimizer rules. sverify's results are right, but your own later queries on that session can show other timestamps, or fail where they write a column's name in another case. Run sverify in a process without a session, or pass a session of your own that has the settings sverify asks for: `report.run(con, my_session)` changes nothing on it ([#5494](https://github.com/AlexanderNenninger/sverify/issues/5494)). 0.12.0 does the same; 0.13 fixes it.
- In SQL, `CAST(floor(x) AS INTEGER)`, also with `round` or `ceil` and to `SMALLINT` or `TINYINT`, is proved without a check that the value fits the type, where the value is known to fit a BIGINT, such as after a filter on `x`; a plain double column is refused already ([#5501](https://github.com/AlexanderNenninger/sverify/issues/5501)). Where it doesn't fit, DuckDB stops, while sverify's run returns rows or ends with an Arrow error. Values that fit are right. Cast to `BIGINT`, or filter to the type's range first. 0.12.0 behaves the same; 0.13 refuses such a cast where the range isn't known.
- A map that holds a timestamp without a time zone, in a new Delta table with `deltalake` 1.6.6: creating the table fails and leaves one that can't be opened. `sverify[delta]` allows 1.6.6. Delete that table's folder, which holds no rows yet, and upgrade `deltalake` to 1.7.0, unless you read tables with a deletion vector on some files only (the entry on #5528 below, which needs 1.6.6). 0.11.0 behaves the same.
- A timestamp in nanoseconds in a Delta table, on DuckDB and Polars ([#5512](https://github.com/AlexanderNenninger/sverify/issues/5512)): added to an existing table, it is stored in microseconds, and the last three digits are cut without a message. In a new table it is stored in full, but the next refresh can't read it. Cast to microseconds on purpose, before sverify reads the data: sverify refuses a cast in the query, in SQL and in Ibis, so cast the source's data, for example `table.cast(...)` to `pa.timestamp("us")` in Arrow, which raises if a value has finer digits. Spark refuses nanoseconds. 0.11.0 behaves the same; 0.13 fixes it.
- With `deltalake` 1.7.0, sverify can't read a Delta table in which a file with a deletion vector is listed before one without, the usual state after a `DELETE` on one of several files, or a `MERGE`, with deletion vectors on Databricks or Spark ([#5528](https://github.com/AlexanderNenninger/sverify/issues/5528)). `DeltaSource.snapshot()` and any node over the table stop with `TypeError: Invalid argument error: Column 'deletion_vector.storageType' is declared as non-nullable but contains null values`. No wrong rows. It is a bug of `deltalake` 1.7.0, which a fresh `pip install 'sverify[delta]'` takes; `pip install 'deltalake==1.6.6'` works, but then the map of timestamps entry above, which advises 1.7.0, applies to a new table with such a map: use 1.6.6 only where you read such tables, and 1.7.0 where you create tables with a map of timestamps. A sink that replaces such a table isn't affected. 0.11.0 behaves the same.
- If any other tool commits to a stored node's Delta table, the node starts over at its next refresh in a new process. Rows that its source no longer has are then gone from the table, without an error ([#5516](https://github.com/AlexanderNenninger/sverify/issues/5516)). That includes commits that change no rows, such as a table description or a column comment. Table properties, table features, `OPTIMIZE` and `VACUUM` are safe (table features from 0.12.1 on), and so is a constraint that the node's query guarantees; otherwise the next refresh stops with an error. Don't write to such a table with other tools. Set descriptions and comments while the source still has every row, and refresh the node before it drops any. If rows are already gone, the table's version before that refresh still has them until a vacuum removes its files. 0.10.0, 0.11.0 and 0.12.0 do the same.
- On DuckDB, a join written with commas can take very long: `FROM t, u WHERE t.a = u.a AND t.b = u.b` compares every pair of rows as soon as the `WHERE` has more than one term ([#5519](https://github.com/AlexanderNenninger/sverify/issues/5519)). Three tables of 4,000 rows took two minutes, and 0.006 seconds with `JOIN`. The rows are right. Write `t JOIN u ON t.a = u.a AND t.b = u.b`, and filters in the `WHERE`. 0.11.0 behaves the same with two tables.
- Every other known issue of 0.12.0, among them #5356, #5368, #5369, #4315, #5249, #5250, #5262, #5295, #5352, #5230, #5296 and #5309, is unchanged.

## 0.12.0 (2026-12-23)

0.11.0 can return wrong values and rows under a proved verdict, and 0.12.0 fixes the cases we know of, except those under Known issues. Most fixes now raise or refuse where the old release answered; the others return the right value. The upgrading page lists every case. The main groups are these.

### Clauses of a SQL query that were ignored

0.11.0 dropped some clauses of a SQL query when it read it, so a proved query could return other rows than the SQL it came from. 0.12.0 reads each of them as the engine does, or refuses the query with an `UnsupportedError` that names the clause. Rows that a plan with one of these returned or stored under 0.11.0 can be wrong. Run the plan again with 0.12.0 and compare. Where 0.12.0 refuses the query now, rewrite it first. Otherwise, the first refresh with 0.12.0 computes the stored node again and replaces its table. It stops with a `ValueError` and writes nothing for a node with an `arrives_within` on a `DeltaSink`, and for one over `from_query` or `from_files` if a stored row isn't in the new result. Write such a node to a new sink and compare. A node that keeps final time buckets and reads a corrected table keeps the wrong values in those buckets, with only a general warning: write it to a new sink too.

- A `QUALIFY` in a CTE, a derived table, a side of a join, an operand of `UNION ALL` or an `EXISTS`, the usual way to keep the latest row per key, was dropped ([#5335](https://github.com/AlexanderNenninger/sverify/issues/5335)). With `a = 1, 2, 2, 5, NULL`, `SELECT count(*) AS n FROM (SELECT a FROM t QUALIFY row_number() OVER (ORDER BY a) = 1) x` returned 5 where DuckDB returns 1, and the report said `proved`. It is now read. In the outermost `SELECT` it was read right.
- A `LIMIT`, `ORDER BY` or `OFFSET` after a query in parentheses was dropped: `SELECT a FROM ((SELECT a FROM t) LIMIT 1) s` returned every row of `t` ([#5329](https://github.com/AlexanderNenninger/sverify/issues/5329)). The same held for a statement in an OpenLineage event ([#5332](https://github.com/AlexanderNenninger/sverify/issues/5332)). Such a clause is now refused; write it inside the parentheses, or, where the query there has a `LIMIT` of its own, select from it: `SELECT * FROM (…) AS q LIMIT 1`. After `TABLE t`, as in `(TABLE t ORDER BY c LIMIT 1)`, it was dropped too, and is now read ([#5340](https://github.com/AlexanderNenninger/sverify/issues/5340)).
- A join in parentheses that starts with a query was dropped where the parentheses have no alias: `SELECT count(*) AS n FROM ((SELECT a FROM t) y JOIN u z ON y.a = z.a)` counted the rows of `t` ([#5350](https://github.com/AlexanderNenninger/sverify/issues/5350)). It is now refused; give the parentheses an alias, `(… JOIN …) AS s`.
- After `GROUP BY ALL`, a `UNION` with a query in parentheses was dropped: `SELECT a FROM t GROUP BY ALL UNION (SELECT a FROM u)` returned the first query's rows ([#5354](https://github.com/AlexanderNenninger/sverify/issues/5354)). It is now refused; put the first query in parentheses too.
- `SELECT *` over a `VALUES` whose alias names fewer columns than it has lost the others: `SELECT * FROM (VALUES (1, 'a'), (2, 'b')) v(x)` returned `x` where DuckDB returns `x` and `col1` ([#5331](https://github.com/AlexanderNenninger/sverify/issues/5331)). It now returns both.
- `ORDER BY (2)`, a position in parentheses, was read as a constant, which sorts nothing, `ORDER BY +2`, a constant in DuckDB, as the position 2, and `ORDER BY +c`, the table's `c`, as the output column `c` ([#5336](https://github.com/AlexanderNenninger/sverify/issues/5336)). The first is now read as the position; the other two are refused.
- `ORDER BY c` after `SELECT * REPLACE (0 - c AS c)` sorted by the table's column, where DuckDB sorts by the replaced one ([#5337](https://github.com/AlexanderNenninger/sverify/issues/5337)). It is now refused, also after `RENAME`; sort by the column's position, or in a `SELECT` around it.
- In Spark SQL, `count(* EXCEPT (b))`, `count(DISTINCT *)` and `count(*, a)` were read as `count(*)`, which also counts the rows Spark leaves out for a NULL or as duplicates ([#5329](https://github.com/AlexanderNenninger/sverify/issues/5329)). All three are now refused. For the first and the last, write `count(CASE WHEN a IS NOT NULL AND … THEN 1 END)` with the columns named; for `count(DISTINCT *)`, count the rows of a CTE `SELECT DISTINCT a, … FROM t WHERE a IS NOT NULL AND …`.
- An ODCS rule that counts groups of a sample, an `UNPIVOT` or a renamed column was read as `sv.rows_per`, a statement about other rows ([#5333](https://github.com/AlexanderNenninger/sverify/issues/5333)). It is now listed under `unread`.

All of these were confirmed on 0.11.0. Some words that DuckDB rejects, and the lift read past, are refused too: `GROUP BY DISTINCT`, `GROUP BY … WITH ROLLUP`, `CUBE` or `TOTALS`, `LIMIT n BY` and `ORDER BY … WITH FILL`.

### Decisions on a rounded double

An engine adds doubles in an order of its own, so a `SUM`, an `AVG` or a statistic of doubles comes out rounded differently from run to run. 0.11.0 treated such a value as exact wherever a plan reads it again, and a proved plan could return a wrong value or drop a group. 0.12.0 refuses these plans, and a plan that ran before may now raise `RouteError`. The shapes, each with an example:

- An aggregate that orders by the value or counts its distinct values: `first(x ORDER BY total)`, `COUNT(DISTINCT total)` ([#5200](https://github.com/AlexanderNenninger/sverify/issues/5200)). The most frequent value (`MODE`) and a remainder of it, `total % 1.0`, are refused too ([#5202](https://github.com/AlexanderNenninger/sverify/issues/5202)).
- A `HAVING` on a sum of sums: `HAVING SUM(subtotal) > 100` with `subtotal` a sum of doubles ([#5214](https://github.com/AlexanderNenninger/sverify/issues/5214)). It is refused also far from the threshold, where 0.11.0 was right, because the check that runs on the data covers only a plain sum ([#5223](https://github.com/AlexanderNenninger/sverify/issues/5223)).
- A square root, logarithm or arc function of the value, or arithmetic on it close to the largest double, under a proved `IS NOT NULL`: `sqrt(0.1 - avg_x)` ([#5204](https://github.com/AlexanderNenninger/sverify/issues/5204)).
- A difference computed from the value under a proved sign: `0.1 - avg_x >= 0` ([#5205](https://github.com/AlexanderNenninger/sverify/issues/5205)).
- With `reproducible=` or a sink's default: a ranking, limit or grouping on the value ([#5201](https://github.com/AlexanderNenninger/sverify/issues/5201)). The verdict was right, but two runs could return different rows.

To keep such a plan, decide on an exact value: sum decimals or integers, for example `_.amount.cast("decimal(18, 2)").sum()`, or store the aggregate in a node of its own and rank or filter what it stored.

The first four cases are about plans verified under the portable semantics; `semantics="polars"` and `semantics="spark"` count as portable here. A plan verified under `semantics="duckdb"` still runs on DuckDB, since its verdict is about DuckDB's own values, unless the run has `reproducible=` or writes a sink. A postcondition that the rounding can change is not proved under it.

### `corr` of very small or very large spreads

`corr` of values whose spread (largest minus smallest) is tiny or huge returned a wrong number: 0.8998 for 1.0 near 1e-81 and 0.0 for 1.0 near 1e77 on Spark and Polars, -1.0 for -0.78 near 1e-162 on DuckDB, and -1.0 on Spark for values below about 1e-162 ([#5191](https://github.com/AlexanderNenninger/sverify/issues/5191), [#5117](https://github.com/AlexanderNenninger/sverify/issues/5117)). It now raises "overflow to infinity" where a spread, or the product of the two, is outside about 3e-145 to 8e140 (for two equal sides, below about 6e-73 or above about 3e70).

### Other wrong values

- A report verified with `semantics="duckdb"` whose plan divides doubles could run on Polars or Spark as an exact transfer. Polars divides by a literal through its reciprocal, which can be off in the last bit: `x / 3.0` at `x = 2.1` returned 0.7 on Polars and 0.7000000000000001 on DuckDB ([#5114](https://github.com/AlexanderNenninger/sverify/issues/5114)). Such a report is now refused on Polars and Spark; verify it with `semantics="portable"` to run the plan there.
- On Polars, a plan that builds a list from other lists, as `ibis.array([t.a, t.b])` does, joined the inner lists into one, so `.length()` was wrong and a filter on it dropped rows ([#5126](https://github.com/AlexanderNenninger/sverify/issues/5126)). It now returns the right value.
- A data check on your own Ibis table on DuckDB accepted rows that break a `Decimal` bound with more than three decimals, and the ODCS export published the rounded bound ([#5146](https://github.com/AlexanderNenninger/sverify/issues/5146)); a bound above about 1.4×10¹⁴ that ends in zeros was exported with an exponent that DuckDB reads as a double ([#5153](https://github.com/AlexanderNenninger/sverify/issues/5153)). Both now give the right value; publish these contracts again.
- Pipe syntax in SQL (`FROM t |> LIMIT 1 |> WHERE x > 1`) was read with its steps in another order: a filter or an `ORDER BY` after a `LIMIT` ran before it, and `|> AGGREGATE … GROUP BY 1` grouped by the constant 1, so a proved plan could return wrong rows. Sverify now refuses pipe syntax, in dbt models and OpenLineage events too; write each step as a CTE instead ([#5276](https://github.com/AlexanderNenninger/sverify/issues/5276)).
- On Spark, runs in several threads of one session that each have a table of the same name could read each other's rows, without a message and under a proved verdict ([#4499](https://github.com/AlexanderNenninger/sverify/issues/4499)). Each run now reads its own. Results that 0.11.0 computed that way may be wrong; compute them again.

All of these were confirmed on 0.11.0.

### Refreshes

A refresh of a node that filters on a `SUM` or `AVG` of doubles, such as `HAVING SUM(amount) > 100`, could store a table without a group that belongs in it, or with one that does not, where a group's sum lies so close to the threshold that the engine's rounding decides: a refresh never made the check that a run makes ([#5207](https://github.com/AlexanderNenninger/sverify/issues/5207)). It concerns:

- a node of several transforms where a later one filters, sorts or groups by a double an earlier one computes;
- a node with such a filter and a `LIMIT`, a window, a `COUNT(DISTINCT …)`, a `MIN` or a `MAX`, or with the filter in a transform fused under another one;
- without pandas, which `sverify[polars]` does not bring, any node with such a filter, where 0.11.0 also stored plain sums and averages of doubles as the engine rounds them and said nothing.

Two jobs that refreshed one node on the same source versions could leave rows in the sink twice, or raise a `DeltaError` at each refresh of one job until it was restarted ([#5217](https://github.com/AlexanderNenninger/sverify/issues/5217)).

Refresh each such node once with 0.12.0: it replaces the table with the right rows, except for a node that resumes over final time buckets, which keeps its stored rows, or it raises a `PreconditionError` that counts the groups too close to the threshold. Then write the aggregate to a sink of its own and filter in the next node.

If another writer changed the rows of a stored table (an `UPDATE`, a `DELETE`, a `RESTORE`) and the job was then restarted, the final time buckets that only the sink held were lost without a message ([#4595](https://github.com/AlexanderNenninger/sverify/issues/4595)). The refresh now raises and writes nothing; write the node to a new sink, and keep the old table for those buckets. An `OPTIMIZE` or a changed table property doesn't stop it.

Also fixed: negating a `DECIMAL(37, 37)` on Spark lost its last decimal place ([#5158](https://github.com/AlexanderNenninger/sverify/issues/5158)).

### Before you upgrade

- Note the version of each sink, and don't run `VACUUM` or expire snapshots until the first refresh with 0.12.0 is checked. The first refresh computes every stored node again, once, and writes its table in full; the old version is what you return to.
- A node with a `SUM` of doubles that is fused into a stored node is now refused, also where the stored node does not use the sum. 0.11.0 ran it. Write the node to a sink of its own ([#5232](https://github.com/AlexanderNenninger/sverify/issues/5232)).
- The first refresh also stops where a stored node would lose a row that only its sink holds: it raises a `ValueError` and the sink keeps its rows. Write the node to a new sink, or stay on the earlier version ([#5136](https://github.com/AlexanderNenninger/sverify/issues/5136)). A node that drops its final time buckets (`arrives_within`) on a 0.11 `DeltaSink`, or your own sink with `keeps_retired = True`, resumes with them instead, with a warning at each refresh that they are not checked against the fixes since ([#4303](https://github.com/AlexanderNenninger/sverify/issues/4303)); upgrade first and change your nodes afterwards. A node that stops dropping buckets, or loses its `arrives_within`, raises on the refresh that would lose them ([#5169](https://github.com/AlexanderNenninger/sverify/issues/5169), [#5176](https://github.com/AlexanderNenninger/sverify/issues/5176)).
- A job that stores several nodes over one `from_query` or `from_files` source, where a node after the first keeps final time buckets (`arrives_within`), and that is started again for each run, can stop after the upgrade although the source has every row, and although it ran under 0.11.0 ([#5356](https://github.com/AlexanderNenninger/sverify/issues/5356)). The error's advice, to bring back a version or write the node to a new sink, isn't enough on its own: give each node a source object of its own. Over `from_query`, also write the node with final time buckets to a new sink, and keep the old one as the record; over `from_files` it goes on with its sink.

### What changes

- A refresh checks the contract of every node it computes, a fused node included; an unproved one raises `UnverifiedRunError`. A refresh of a node that filters on a `SUM` or `AVG` of doubles runs one more query, 20 to 130 % of the time of the node's own query on 10 million rows on one laptop. An `IcebergSource` of format version 1 is refused.
- `sverify check` refuses options it used to ignore (for a dbt project, `--fix`, `--diff`, `--against-sink`, `--require-proved`, the `.sql` options and a `:<node>`). `--memory-limit` takes a whole number and a unit (`2GB`, not `1.5GB`), and `--dialect=""` is a usage error. Three exit codes change, and `--format json` prints one compact document per line. It runs the `sverify-dbt` its own interpreter imports, and the check action at a release tag installs that release.
- A report's JSON is format 7, and `report.unproved` follows the verdict. `Report.run` raises `PostconditionError` where a postcondition left to the data breaks, and `Report.check_inputs` raises where it passed before. `assert_contract(expected=...)` compares every column, and test helpers compare under the contract's `sv.equivalent(...)`. An imported ODCS contract claims less. `transform.verify` takes `tables={...}` or positions, not names as keywords. `run_sharded` takes no `sharded=`, a tolerance is named, calls refuse arguments they misread, and the route `recheck` and `sverify.engines.run`'s `keep=` are gone.
- More casts to `FLOAT` are refused, and a bare `DECIMAL` in a Spark schema is `DECIMAL(10, 0)`. A postcondition on the sign of a double computed from a `SUM`, `AVG` or variance, such as `total * 2 >= 0`, now reads `tested` on an engine where 0.11.0 said `proved` ([#5210](https://github.com/AlexanderNenninger/sverify/issues/5210)); Snowflake's variance and covariance read `tested` as well. DuckDB's `COVAR_SAMP`, `COVAR_POP` and `CORR`, and all of Spark's statistics (`VAR_SAMP`, `VAR_POP`, `STDDEV_SAMP`, `STDDEV_POP`, `COVAR_SAMP`, `COVAR_POP`, `CORR`), are `tested`, not proved: the proofs were about a step that DuckDB's covariance update and Spark's variance update do not run, and 0.11.0's Spark rows cited a theorem about DuckDB's functions. No result changes: DuckDB's `VAR_*` and `STDDEV_*` and all of Polars's statistics stay proved ([#5236](https://github.com/AlexanderNenninger/sverify/issues/5236), [#5240](https://github.com/AlexanderNenninger/sverify/issues/5240)).
- Sverify needs SQLGlot 30.35 and Ibis 12, below 13. Your own sources and sinks state their kind and contract. `sverify-snowflake` carries Snowflake's SQL writer: `from sverify.sql.snowflake import SNOWFLAKE` becomes `from sverify_snowflake.dialect import SNOWFLAKE`. An engine plugin is built against `PLUGIN_API` 19 (0.11.0 had 14) and states it as `built_for`; the checker and the plugins come from one release.

The upgrading page lists more than 130 further corrections of proofs and values by area, and the migration for each change above: [Upgrading](upgrading.md#from-011-to-012). The check action is referenced by this release's tag, `AlexanderNenninger/sverify/distribution/github-action@v0.12.0`.

### Known issues

Rows can be lost or wrong in a stored table, without a message:

- If one job stores two or more nodes over one `from_query` or `from_files` source object (or a source of your own with `restore`) and is started again for each run, only the first node can resume. A node after it with final time buckets stops with an error at each start; if the nodes are refreshed one by one, also where there is no new data. A node without them is computed again at each start and, over a source that forgets rows, loses what the source has forgotten, as under 0.11.0 ([#5356](https://github.com/AlexanderNenninger/sverify/issues/5356)). Give each node a source object of its own; it then reads the source once for each node.
- If a job refreshes the nodes of one `from_query` or `from_files` source separately, and is started again in between, a later refresh of both together can resume one of them from another read. Its sink then lacks rows, and the refresh report says `resumed` ([#5368](https://github.com/AlexanderNenninger/sverify/issues/5368)). The rows stay missing until a start with new data computes the node again, and come back then if the source still has them. Refresh all nodes of a source together, or give each node a source object of its own. To check for missing rows, write the node to a new sink and compare the two tables, or compare the sink with the source; that new sink also repairs the table. 0.11.0 behaves the same.
- If a node aggregates, joins or computes a window over a `from_query` source, or one of your own with `restore`, that no longer returns its old rows, a restart computes each group, partition or join key that gets new rows from what is left. Its stored result is then wrong, for example a total that is too small, without a message ([#5369](https://github.com/AlexanderNenninger/sverify/issues/5369)). Keep the old rows in the source, or run the first refresh after a restart with `audit=True`, which stops where the stored rows differ from a recomputation. 0.11.0 behaves the same.
- If two jobs that read one `from_files` or `from_query` source write the same sink and overlap, under 0.11.0 or 0.12.0, rows can go missing from the sink without a message, and a restart doesn't bring them back ([#4315](https://github.com/AlexanderNenninger/sverify/issues/4315)). A `DeltaSource` isn't affected. Don't let such jobs overlap. To find out whether rows are missing, write the node to a new sink and compare the two tables. The new sink also has the missing rows, as long as the source still has them.
- A node whose `arrives_within` was removed, and which filters on an aggregate such as `n < 4`, can write a wrong row when the source later deletes part of a time bucket the filter had left out ([#5172](https://github.com/AlexanderNenninger/sverify/issues/5172)). Put `arrives_within` back before the source next deletes rows. That does not remove a wrong row already stored: write the node to a new sink, whose oldest bucket can be wrong in the same way if the source has deleted part of it. 0.11.0 has the same gap.
- If you removed a node's whole contract after it had dropped final time buckets into its sink, and any column of its source is then dropped or changes to another type, the next refresh replaces the sink. The final buckets that only the sink held are lost without a message, though a Delta table's earlier versions keep them until a `VACUUM` ([#5172](https://github.com/AlexanderNenninger/sverify/issues/5172)). Keep some contract on the node, or write it to a new sink before the source's schema changes.
- If you move a node to a new sink, the nodes that read it are computed again from it, and their sinks lose the rows that only the old one has, without a message ([#5249](https://github.com/AlexanderNenninger/sverify/issues/5249)). Keep the old table, and give those nodes new sinks too. Before you delete the old table, compare the tables of those nodes as well. Only a Delta sink that 0.11 wrote and 0.12 has not refreshed yet, or such a sink of your own that keeps retired rows and can be read back, stops with an error instead.
- If you upgrade, remove a node's `arrives_within` and rewrite its query in one step, its sink is replaced without a message, and the final time buckets that only the sink held are lost. Upgrade, refresh once and check the result, and change nodes afterwards ([#5250](https://github.com/AlexanderNenninger/sverify/issues/5250)).
- A sink of your own that sets `keeps_retired = True` and can't be read back (no `source()`, or not `writes_atomically`) may hold a row twice after a restart, or after two jobs refreshed the node at once, if the node has a `SUM` or `AVG` of doubles that the store does not keep exactly ([#5222](https://github.com/AlexanderNenninger/sverify/issues/5222)). Implement `source()` and set `writes_atomically = True`. Delta and Iceberg sinks are not affected.
- If you change a quarantine condition and as many rows are set aside as before, the quarantine table keeps the old rows; the node's own table is right. Move the quarantine table away and refresh again ([#4314](https://github.com/AlexanderNenninger/sverify/issues/4314)). 0.11.0 has the same gap.

Something is proved that doesn't hold, or a guarantee is wrong:

- `verify` can prove integer arithmetic that overflows, where one operand is built from literals and NULL ([#5262](https://github.com/AlexanderNenninger/sverify/issues/5262)). DuckDB stops the original SQL with an overflow error; sverify's own run returns the exact number or, in a few forms, stops too.
  - It concerns a `CASE` of literals whose last `THEN` is NULL, such as `CASE WHEN a < 0 THEN NULL ELSE 2147483647 END + a`; a `CASE` with a branch that is such a `CASE`, or a `CASE` of NULLs only; `nullif` of a literal; `coalesce(NULL, 2147483647)`; and `greatest` or `least` of a literal and NULL, or of a literal and a `CASE` of NULLs.
  - To compute at 64 bits, cast the literal: `ELSE CAST(2147483647 AS BIGINT)`. With a `CASE` of NULLs in the expression, `verify` then refuses the query. A cast to `INTEGER` around the sum doesn't help.
  - To keep the `INTEGER` and have the overflow reported, write the `CASE` with only literals and NULL as its branches, and make its last `THEN` a literal.
- A few forms of DuckDB SQL change their meaning before sverify reads them, in a dbt model (sverify-dbt) and in an ODCS contract (`sverify.odcs`) ([#5295](https://github.com/AlexanderNenninger/sverify/issues/5295)). 0.11.0 behaves the same. The issue lists a few rarer forms.
  - `INTERVAL '1 day ago'` is read as one day later. sverify-dbt can report a false test as proved. Importing a contract turns such a rule into another condition, which sverify then assumes, and exporting your own condition publishes the other one. Write `- INTERVAL '1 day'`, and export such contracts again.
  - In a dbt model, a unit that `date_trunc` or `date_diff` takes from a column is read from the column's name, such as `s` for seconds. A false test on `date_trunc` can be proved. Write the unit as text: `date_trunc('day', ts)`, `date_diff('day', a, b)`.
- In a `ROLLUP`, `CUBE` or `GROUPING SETS`, one column that appears twice gives other rows than DuckDB, and the plan is proved ([#5338](https://github.com/AlexanderNenninger/sverify/issues/5338)). The forms are the column under two names (`ROLLUP (b, t.b)`, `GROUPING SETS ((b), (t.b))`), the column with and without parentheses (`CUBE (b, (b))`), and the column beside its position (`ROLLUP (b, 1)` with `b` first). DuckDB counts each spelling as a grouping column of its own, and a selected `b` is NULL in a set that holds only the other; sverify reads one column and keeps the value. With parentheses it is the reverse: DuckDB reads one column, and sverify gives NULL where a set holds the other spelling. A column in parentheses inside a set, as in `GROUPING SETS (((a), b), (a))`, is read as a second column ([#5351](https://github.com/AlexanderNenninger/sverify/issues/5351)). Write each column once, under one name and without parentheses of its own. 0.11.0 behaves the same.
  - One column written with and without quotes, as in `GROUPING SETS (("a"), (a))`, in the same case or another, is counted as two columns, and sverify gives NULL where DuckDB has the value ([#5382](https://github.com/AlexanderNenninger/sverify/issues/5382)). DuckDB reads both as `a`. The way around is the same: write the column one way in the whole query. 0.11.0 behaves the same.
- DuckDB 2.0.0 and 2.0.1 can lose a `LIMIT` without an `ORDER BY` over a `LEFT` or `RIGHT JOIN`, and a proved plan then returns more rows than its limit ([#5352](https://github.com/AlexanderNenninger/sverify/issues/5352)). This is a bug of DuckDB itself: DuckDB alone loses the limit on those versions. It happens on stored tables, where a condition on the join's optional side lies outside the smallest and largest value DuckDB keeps for the column: with `b.w` from 0 to 4, `SELECT a.k FROM a LEFT JOIN b ON a.k = b.k AND b.w < 0 LIMIT 2` returns all 5 rows of `a`, though the report guarantees at most 2. Write an `ORDER BY` beside the `LIMIT`; `OFFSET 0` doesn't help. 0.11.0 behaves the same.
- If you add `max_rows`, or another guarantee about the whole table, to a node that has already dropped final time buckets into its sink, the report can prove it although the sink breaks it: the proof doesn't count the buckets that only the sink holds. Write the node with the new guarantee to a new sink ([#4596](https://github.com/AlexanderNenninger/sverify/issues/4596), [#4516](https://github.com/AlexanderNenninger/sverify/issues/4516)). Confirmed on 0.11.0.
- If another writer changes a stored table, `DeltaSource.contract()` and the pipeline template's catalog still show the guarantees from before. Refresh the node before you build the catalog ([#4318](https://github.com/AlexanderNenninger/sverify/issues/4318)). 0.11.0 has the same gap.
- On DuckDB, arithmetic on a rounded average without a row cap (`max_rows`), or of values past about 2.6e120, can in rare cases overflow to `inf`, or become `nan`, under a proved verdict where the exact result is a number. Sverify refuses the plans that would overflow with an average 0.1 % larger than the exact one can be, which is a precaution and not a proof. It does not cover a division by such an average, which may come out far too small. State a row cap with `sv.max_rows(n)` for values below 2.6e120 to have the overflow checked against a proved bound ([#5230](https://github.com/AlexanderNenninger/sverify/issues/5230)). 0.11.0 has the same gap on DuckDB and Polars; Spark was not run.
- A cast to an `ENUM` written in the query is read as text ([#5377](https://github.com/AlexanderNenninger/sverify/issues/5377)). `min`, `max`, `ORDER BY` and a comparison of two enums use the alphabetical order instead of the declared one, and a text outside the values doesn't raise. Rank the text instead: `ORDER BY CASE s WHEN 'low' THEN 1 WHEN 'mid' THEN 2 WHEN 'high' THEN 3 END`, and the same on both sides of such a comparison; for the largest value, compute the rank `n` in a CTE and take `arg_max(s, n)`. (DuckDB compares an enum with a text literal, `s >= 'mid'`, alphabetically itself.) A table's own `ENUM` column is refused in an Ibis expression and in `sv.sql`. `sv.verify` of a SQL query reads it as text too, whether `tables` gives an Ibis table or the type, `{"t": {"s": "ENUM('low', 'mid', 'high')"}}`: rank it there as well. 0.11.0 behaves the same.
- A `PIVOT` or `UNPIVOT` directly on a `VALUES` is dropped, and the plan is proved ([#5376](https://github.com/AlexanderNenninger/sverify/issues/5376)): `SELECT count(*) AS n FROM (VALUES (1, 2), (1, 3)) v(a, b) UNPIVOT (x FOR k IN (a, b))` gives 2 instead of 4. For an `UNPIVOT`, put the `VALUES` in a CTE and label the columns: `UNPIVOT (x FOR k IN (a AS 'a', b AS 'b'))`. 0.11.0 behaves the same.
- A `FULL JOIN` can return an integer column as text on DuckDB where the query also has a `ROLLUP`, `CUBE`, `GROUPING SETS` or a `SELECT` of only `NULL`s, and the plan is proved ([#5398](https://github.com/AlexanderNenninger/sverify/issues/5398)). `max`, `ORDER BY` and `LIMIT` then compare as text: over 9 and 10, `SELECT max(x.p) AS m FROM (SELECT a AS p, c AS q FROM t) x FULL JOIN (SELECT b, a FROM u GROUP BY ROLLUP (b, a)) y ON x.p = y.a` returned `'9'`. For grouping sets, add an aggregate to the grouped query, such as `count(*) AS n`; in every case, compare the result's column types with `report.output`. 0.11.0 behaves the same.

A proved plan can stop with an error:

- On Spark, a proved plan that joins on an integer key and filters on a sum, a product or the negative of that key can stop with an arithmetic overflow: Spark applies the filter to the other table's key too. The run fails and returns no wrong rows. Spark fixes it in 4.4.0, but 0.12.0 runs on Spark 4.3 only, so the fix does not help its users yet. Add `org.apache.spark.sql.catalyst.optimizer.InferFiltersFromConstraints` to the list in `spark.sql.optimizer.excludedRules` on your Spark session (keep the rules already there) and pass the session to `run`, or bound the other key in `requires`. A later release sets the exclusion itself ([#5151](https://github.com/AlexanderNenninger/sverify/issues/5151)).
- A proved plan that uses `pow` or `^` can raise on DuckDB when `ieee_floating_point_ops` is turned off (it is on by default): zero raised to a negative power stops the query, and sverify only warns before the run. No wrong value is known. Keep the setting on; `semantics="portable"` does not avoid it ([#5171](https://github.com/AlexanderNenninger/sverify/issues/5171)). 0.10.1 and 0.11.0 have the same gap.
- On Spark, a proved query with a `FULL JOIN`, a constant column and an `ORDER BY` can fail with an internal Spark error (`PLAN_VALIDATION_FAILED_RULE_IN_BATCH`), and nothing is written. Set `spark.sql.lightweightPlanChangeValidation` to `false` on the Spark session to run it ([#5296](https://github.com/AlexanderNenninger/sverify/issues/5296)). 0.11.0 fails the same way.
- Under `semantics="duckdb"`, a report can say `proved` for a plan that calls a square root, a logarithm, `asin`, `acos` or `pow` on a value computed from a sum, an average or a statistic of doubles, or that divides by such a value, for example `sqrt(0.1 - AVG(x))` with `x` at most 0.1. If DuckDB's rounded value leaves the function's domain, or is zero as a divisor, where the exact one doesn't, the run stops with a domain error or a division by zero; no wrong rows are returned ([#5309](https://github.com/AlexanderNenninger/sverify/issues/5309)). Keep the argument inside the domain, for example `sqrt(greatest(0.1 - AVG(x), 0.0))`, and a divisor that is never negative above zero, for example `1.0 / greatest(0.1 - AVG(x), 1e-300)`. 0.11.0 has the same gap.
- `SELECT * FROM t WHERE FALSE` can lose its column types ([#5339](https://github.com/AlexanderNenninger/sverify/issues/5339)): `Report.run` returns text, decimal, BOOLEAN, date, time, timestamp and list columns as BIGINT, on DuckDB, Polars and Spark. The same happens under a filter the preconditions rule out, and `SELECT coalesce(b, c::VARCHAR) AS x FROM t WHERE FALSE` is proved and stops on DuckDB with a `BinderException`. The result has no rows, so no value is wrong, but a table you create from it gets the wrong column types. Pass `optimize=False` to `run` to avoid both. Nodes keep their types, and so do the Delta tables they write. 0.11.0 behaves the same on DuckDB and Polars.

Other:

- A node whose source forgot rows stops without writing, and its sink keeps its rows; a later release lets such a node resume ([#5165](https://github.com/AlexanderNenninger/sverify/issues/5165)). Write the node to a new sink, and keep the old one as the record of the earlier rows.
- Ibis's own `execute` of the expression a transform returns may still round a `Decimal` with more than three decimals to three. Run the plan with `Report.run` ([#5149](https://github.com/AlexanderNenninger/sverify/issues/5149)).

### The docs, docstrings and messages say "portable semantics"

The semantics sverify verifies under is called the portable semantics
everywhere you read about it: the docs site, the READMEs, the docstrings, the
agent skills, the messages of reports and refusals, and the checker's own
errors, shim texts and notes. The API already said `semantics="portable"`
(#1288). The page Reference semantics is now
[Portable semantics](portable-semantics.md), and its old address on the site
redirects to it. Lean keeps its name for the profile, `Profile.reference`. A
date or timestamp out of range is now "outside the portable profile's dates"
or "outside the portable profile's timestamps" (#4227).

### T-SQL lift: a script's opening read in linear time

The unpublished `sverify-fabric` package (#3016) reads the word a T-SQL
script opens with, which decides whether it is an incremental preamble, in
time linear in the script's length. A run of whitespace or comments before
it could take exponential time before. A word inside a comment no longer
counts as the opening.

### A parameter's condition is listed under `sverify_context`

- The report lists a condition on an unbound `ibis.param`, stated with
  `sv.verify(expr, requires=...)`, under `sverify_context`, the context's
  name, where 0.11.0 listed it under `parameters`
  ([#3949](https://github.com/AlexanderNenninger/sverify/issues/3949)).

### Every chosen engine behaviour cites a current fact

Each behaviour an engine profile chooses now names the fact that records it,
and no option cites a superseded fact
([#3569](https://github.com/AlexanderNenninger/sverify/issues/3569),
[#3601](https://github.com/AlexanderNenninger/sverify/issues/3601)). The
options `ntile_spread` and `null_join_keys` are gone: every engine gave the
one value each had
([#3571](https://github.com/AlexanderNenninger/sverify/issues/3571)). The
unused `ProfileTable.realize` field is gone
([#3575](https://github.com/AlexanderNenninger/sverify/issues/3575)).

### An engine's own fields move to its `EngineProfile`

`ProfileTable`, the type the reference and the core share, no longer carries
`alsoProbed` or `missing`: an engine's later probed versions and the functions
it lacks are fields of its `EngineProfile` and its `EngineEntry`
([#3575](https://github.com/AlexanderNenninger/sverify/issues/3575)). Each
`EngineProfile` also states `exactRuns`, whether a theorem covers the engine's
exact run (true for Polars, false for DuckDB and Spark), and the checker's `--options`
output reports it per profile as `exact_runs`
([#3811](https://github.com/AlexanderNenninger/sverify/issues/3811)).
An engine package from outside sverify moves those two fields from its table
to its rows and states `exactRuns` there; until it does, its Lean sources
don't compile. The `versions` the output reports are unchanged.

### SQLGlot 30.35 or later is required

sverify now requires `sqlglot>=30.35.0,<30.36`, where it required `>=30.8.0`. The
floor is the version the tests run, so sverify no longer installs beside SQLMesh,
which pins 30.8 (maintainer's ruling, 2026-12-13). With it, the SQL lift lifts
`a UNION b INTERSECT c` and a `SEMI` or `ANTI JOIN … USING` with its key unqualified,
which it refused before
([#3578](https://github.com/AlexanderNenninger/sverify/issues/3578)).

### Ibis is capped below 13

sverify and sverify-dbt now require `ibis-framework>=12.0.0,<13`. The Ibis
producer reads Ibis's operations, so a new major release could change what a
plan means without anyone having tested it. The cap rises in the release that
tests the next Ibis
([#3582](https://github.com/AlexanderNenninger/sverify/issues/3582)).

### A proved SQL `verify` reads no output types

`verify` reads the types of a SQL query's output, through DuckDB's
`DESCRIBE`, only when it searches for a counterexample, where they print
dates and timestamps as such. A SQL `verify` that proves every postcondition
no longer imports DuckDB or opens a connection for them
([#3588](https://github.com/AlexanderNenninger/sverify/issues/3588)).

### A recheck of an exported plan asks what `verify` asked

`Report.from_substrait` used to rebuild the checker's request from part of the
manifest. It lost the context source's one row, the columns, the observation
and the engines, so a postcondition that `verify` proved could come back
unproved, such as `CURRENT_DATE` not being NULL. The export now stores
every fact of the request, and both paths build it the same way
([#3597](https://github.com/AlexanderNenninger/sverify/issues/3597)). A
manifest exported by an older version still loads, with the facts it lacks
left open.

### `to_sql` names a rewrite's preconditions in one checker call

`Report.to_sql(optimize=True)` names the preconditions the rewritten SQL rests
on. It used to ask the checker once per precondition. The checker now tries
them in turn on one request, so a contract with many preconditions writes its
SQL faster, with the same comment
([#3603](https://github.com/AlexanderNenninger/sverify/issues/3603)).

### Scan descriptors group their own files

- `Scan` gains `partition_columns`, `partition_values`, `deleted_by_file`
  and `runs`, which the Polars and Spark scans called as copies of their own.
  The engine packages now call them, so `PLUGIN_API` is 18: engine packages
  need the same release
  ([#3616](https://github.com/AlexanderNenninger/sverify/issues/3616)).

### A portable verdict no longer depends on the installed engines

An observation that states its doubles (`sv.equivalent(floats="exact")` or a tolerance) is now judged on the engines whose profiles the checker holds (DuckDB, Polars and Spark), whatever engine packages are installed. Before, only the installed engines counted. So with only some engines installed, a report could read "no engine meets the lenses' doubles" where an uninstalled engine meets them, and the same plan verified differently on another machine. Such a report now shows the observation met, with the same verdict and `lenses:` line everywhere. An out-of-tree engine's doubles are judged on its own route ([#3652](https://github.com/AlexanderNenninger/sverify/issues/3652)).

### A refusal says whether it reads the clock

`UnsupportedError.reads_clock` is true when the refused construct reads the clock, such as `CURRENT_TIMESTAMP` or `NOW()`, and false for `random()` and `uuid()`. A tool that can supply the run's time as a constant can offer it in the construct's place. sverify-dbt now reads it to point a clock function at dbt's `run_started_at`, so every clock function the SQL lift refuses gets that hint ([#3681](https://github.com/AlexanderNenninger/sverify/issues/3681)).

### A Polars `AVG` of doubles is Polars's `mean`

- The plan no longer wraps a double `AVG` in a `COUNT` and `CASE` guard on
  Polars: Polars's `mean` of no values is `NULL` under the streaming engine
  ([polars-mean-empty](../engines/polars/facts/polars-mean-empty.json)), so
  `empty_group_aggregates` now applies only to the aggregates an engine
  renders through a sum: `SUM`, `array_agg` and the integer `AVG`
  ([#3741](https://github.com/AlexanderNenninger/sverify/issues/3741)).

### Per-group state stays on the engine

- A maintained aggregate, `DISTINCT` or semi join keeps its state per group
  where the engine keeps the view's rows. A refresh reads only the groups
  its change touches, so the driver's memory no longer grows with the number
  of groups on Polars and Spark
  ([#3746](https://github.com/AlexanderNenninger/sverify/issues/3746)).

### Sinks replaced by the engine

- A Delta or Iceberg sink's first write, and every write that replaces its
  rows, now commits Parquet files the node's engine writes, on DuckDB,
  Polars and Spark. The state no longer comes back to the Python process,
  so a replace after a conflict or a deploy takes no driver memory for it
  ([#3746](https://github.com/AlexanderNenninger/sverify/issues/3746)).
- A sink's file statistics come from the files' footers. A Spark-written
  sink records no bounds for double columns, since Spark's footers give NaN
  as their maximum.
- `Runtime` gains `write_files` and `footer_bounds`, and the engine
  packages import `sverify.profiles.probed_footer_type`. `PLUGIN_API` is
  15: engine packages need the same release.
- A DuckDB-written sink records no bounds for double columns: DuckDB takes
  -0.0 and 0.0 as equal, so its maximum over both may be -0.0, which Iceberg
  and delta-rs order below 0.0.

### Iceberg tables on S3 read natively by every engine

An Iceberg table on S3 now reaches DuckDB, Polars and Spark as the Parquet files of its version, with its position and equality deletes, instead of being read into Python first. DuckDB and Polars read the files with the S3 options of the table's FileIO, credentials a REST catalog vends included; sverify writes them nowhere. Spark reads with its own credentials. On a cluster or Spark Connect, it refuses a table with more deleted positions than its query plan holds (10,000 in a file, 100,000 in all), since sverify reads them in the driver. A table in another store, or one whose catalog signs each S3 request, still reads through Arrow ([#3760](https://github.com/AlexanderNenninger/sverify/issues/3760)).

Polars now reads a Delta table on S3 with the source's `Storage` options. Before, it used the default credential chain alone, so a table behind explicit keys or a custom endpoint failed to read.

### `abs` of a double clears the sign

`abs(-0.0)` is now `+0.0`, as IEEE and DuckDB, Polars and Spark give it ([D57](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d57-a-doubles-abs-clears-the-sign), [#3774](https://github.com/AlexanderNenninger/sverify/issues/3774)). Before, the reference kept the sign. The default observation sees no difference; one that keeps the sign of a zero does, and a stored sink is recomputed once.

### A run on Polars names the theorem that covers it

Where a plan is on Polars's exact route and runs as written, with its
preconditions checked on the rows it reads, the translated route's line names
`ContractCheck.verified_polars_runs_exact` (and
`ContractCheck.keys_polars_runs_exact` for reported keys): the run is covered
end to end, on the reference's verdict, and it trusts that Polars runs the
plan the checker writes, as [trusted-base.md](trusted-base.md) states
([#3811](https://github.com/AlexanderNenninger/sverify/issues/3811)). The run
itself doesn't change: the same route, plan, class and evidence.

The check of the preconditions and the run are two reads, so the line names the
theorem only over inputs that can't change in between: Arrow tables, tables
DuckDB holds, and Delta or Iceberg tables at one version. Over plain Parquet
files the plan runs the same, without the name.

### The check of a `SUM`'s overflow is proved

Where sverify can't bound a `SUM`, the job checks on the data that it fits its
type. A theorem now covers that check under the reference, for integer and
decimal `SUM`s of an aggregate
([#3811](https://github.com/AlexanderNenninger/sverify/issues/3811)): if the
check passes, no such `SUM` leaves its type. Window `SUM`s and a
`SUM(DISTINCT x)` of anything but a decimal have no theorem yet. The checker's
report says in `assumed_check.covered` whether the theorem covers its checks.

### As-of joins on Spark run as a union and one window

- On Spark, `sv.asof_join` and a lifted `ASOF JOIN` run as a union of both
  tables and one window, still in one sorted pass
  ([spark-asof-union-window](../engines/spark/facts/spark-asof-union-window.json)).
  Spark 4.3's own `ASOF JOIN` is not used: it reads a key group again for
  each left row, so a join with many rows per `by` group does not finish
  ([spark-asof-join-scan](../engines/spark/facts/spark-asof-join-scan.json),
  [#3933](https://github.com/AlexanderNenninger/sverify/issues/3933)). Your
  own Spark session no longer needs `spark.sql.join.asofJoin.enabled`.

### An as-of join with a tolerance runs in a proved form

Polars runs an `asof_join` with a tolerance as its own as-of join, and Spark
as its union and window, then the tolerance's condition on each matched pair. Lean now proves that this
form returns only results the plan allows (`Rel.tolerateSites_refines`), so
the step is out of the trusted base ([#3833](https://github.com/AlexanderNenninger/sverify/issues/3833)).
The writers take the form where the checker reads the join as
`sverify.asof_join`'s ranking, with the bound and the `on` column numbers of
one kind. Polars now refuses a tolerance whose bound is of another kind than
the `on` column, as Spark did, and a NULL tolerance, which matches nothing and
which the proof doesn't cover. DuckDB runs both as the plan's range join.

### The SQL plugin interface: `Lifted`, the core's semantics check, and the report's front-ends

- `sverify.profiles.Lifted` is the type a SQL front-end's `lift` returns, now part of the plugin interface. `plan` and `schema` are required, and `differences`, `context` and `partial_sums` default to claiming nothing. `sverify.sql_lift.Lifted` is the same class. `sverify.sql_lift` is a toolkit for engine packages, outside the 1.x promise ([stability](stability.md#the-python-api)).
- Sverify reads a dialect's SQL under its own engine's semantics or `portable` only, and refuses any other before the front-end's lift runs. `sv.sql(dialect="spark", semantics="duckdb")` was already refused, by the lift; a front-end from outside that forgot the check was asked to lift under it.
- `Report.sql_front_ends` names the front-end that read each dialect of the transformation's SQL, DuckDB's included, as a `sverify.types.Reading` with its `dialect`, `package`, `version` and `assumes`. The report's JSON and the OpenLineage contract facet carry it under the optional key `sql_front_ends` ([#3842](https://github.com/AlexanderNenninger/sverify/issues/3842)).

### Snowflake's function rows cite the theorems that prove them

Snowflake's overflow, division, domain-error, NaN-equality, string and
`float_to_int` rows are now reported as proved, by `Rel.snowflake_sound`,
`Rel.snowflake_sound_or_raises` or `Lowering.snowflake_refuses`. Decimal rows
and the double functions the lowering doesn't cover have rows of their own,
still tested ([#3854](https://github.com/AlexanderNenninger/sverify/issues/3854)).

- Snowflake's `fp.log` row at `on_domain_error` is proved: the lowering refuses
  every logarithm, which `Lowering.snowflake_refuses` states
  ([#3855](https://github.com/AlexanderNenninger/sverify/issues/3855)).

### Snowflake's SQL writer comes with `sverify-snowflake`

- Breaking: Snowflake's SQL writer moved from sverify to the `sverify-snowflake`
  package, which `pip install 'sverify[snowflake]'` installs
  ([#3872](https://github.com/AlexanderNenninger/sverify/issues/3872)). Without
  it, `dialect="snowflake"` raises `EngineMissingError`, which names the extra.
  `from sverify.sql.snowflake import SNOWFLAKE` becomes
  `from sverify_snowflake.dialect import SNOWFLAKE` ([upgrading](upgrading.md#from-011-to-012)).
- The writer's refusals of what Snowflake does not run yet point to the open
  coverage issues, as the other engines' do.
- `PLUGIN_API` is now 17: sverify no longer carries Snowflake's writer, so a
  `sverify-snowflake` from an earlier release cannot load. Engine packages need
  the same release.

### Double `%` and `//` verify on Polars by a grouping key

Polars divides by a column it holds at the frame's height with its exact
kernel, and by one value through the reciprocal. sverify now tells the two
apart where the plan shows it: under `semantics="polars"`, `%` and `//` of
doubles verify where the divisor is a grouping key, arithmetic over one, or
any divisor over a relation of at most one row, and a double division by
such a divisor gets the exact quotient's bound on Polars again (#3909). By a
table's column, a constant, a `CASE` of constants or a context value they
stay refused, since a caller's frame or a partition can hold a column as one
value, and the refusal names the cause and the ways out: DuckDB, Spark or
`unverified=True`.

### `Dialect.asof_join` takes the two sides' aliases and kinds

- Breaking for a dialect plugin: `Dialect.asof_join` has two more
  parameters, keyword-only and required: `aliases`, the names of the two
  sides, and `kinds`, the kinds their keys and `on` columns are compared at.
  Spark's dialect needs them to write the join as one relation over both
  sides ([#3933](https://github.com/AlexanderNenninger/sverify/issues/3933));
  a dialect that writes its engine's own as-of join takes them and reads
  neither.
- `PLUGIN_API` is now 16: a dialect that overrides `asof_join` with the
  earlier signature fails when the writer calls it, so engine packages need
  the same release.

### Engine library-function bounds cover subnormal results

The extra error sverify charges an engine whose elementary function differs
from the reference's (Polars's `log10`, `log2` and `pow`, Spark's `StrictMath`
calls) was relative to the result's magnitude only. Where the result could be
0 or subnormal, the bound was 0 while one rounding there can still lose half
an ulp of the smallest subnormal. The bound now carries that absolute term
too ([#3958](https://github.com/AlexanderNenninger/sverify/issues/3958)).

### A left join's condition no longer guards an expression above the join

A report can now list "may raise" above a left join where it listed none. An
engine may evaluate a filter above a left join on pairs that the join's
condition rejects, so the condition no longer rules out a division or a cast
above the join ([#3993](https://github.com/AlexanderNenninger/sverify/issues/3993),
[#4019](https://github.com/AlexanderNenninger/sverify/issues/4019)). Guard the
expression itself with a `CASE`, or state a precondition on the column
([The raise set](rejections.md)). A postcondition the condition proves stays
proved: the rows the join returns still meet it.

A plan with a left join over a filtered right side can now be guard-free, so
`Report.run` may drop its per-row checks where a theorem covers the engine's
writer.

### Iceberg sink finds removed rows with Arrow compute

When `IcebergSink` writes a change as position deletes through Arrow, it now finds the positions of the removed rows with Arrow compute instead of walking each data file row by row in Python. On 1,000 rows removed from a 1,000,000-row table in four files, the search takes 0.1 s instead of 0.42 s. The positions it writes are unchanged ([#4062](https://github.com/AlexanderNenninger/sverify/issues/4062)).

### A virtual table's timestamp cells have their column's precision

The checker reads a timestamp cell of a virtual table in its column's unit
([#4077](https://github.com/AlexanderNenninger/sverify/issues/4077)). A
`precision_timestamp(9)` column's cells are counts of nanoseconds at precision 9, and the
written plan keeps them at that precision. A cell of another precision than its column's
is refused with `VALUES column … cannot hold …`. Before, a plan from another producer whose
cell in a nanosecond column was labelled microseconds, or used the older `timestamp`
literal, was accepted and its count read as nanoseconds, a factor of 1,000 off. A literal
finer than microseconds in an expression is still refused, now with the nanosecond
timestamps' message ([D61](decisions.md#d61-timestamp-precisions)).

### Clock arithmetic is proved for a clock from 1900 to 2999

- A plan that reads `CURRENT_TIMESTAMP`, `CURRENT_DATE`, `ibis.now()` or
  `ibis.today()` is now proved for a clock from 1900-01-01 to before
  3000-01-01. Before, the clock could be any date or timestamp the
  reference holds, so `today() - 7 days` was unproved, with a need no
  contract could state.
- The report lists the range under `sverify_context`, and each
  `Report.run` checks it on the time it binds; a run outside it raises
  `PreconditionError`. SQL from `Report.to_sql` reads the engine's own clock
  and assumes the range
  ([#4109](https://github.com/AlexanderNenninger/sverify/issues/4109)).

### Large Arrow tables run on Spark's executors

- On Spark, an Arrow table of more than 1 MiB now reaches Spark as rows its
  tasks build, not as a relation the driver holds, which Spark's optimizer
  evaluates on the driver. An as-of join over two Arrow tables of a million
  rows a side, which ran out of the default 1 GB heap, takes about 10 s
  ([#4117](https://github.com/AlexanderNenninger/sverify/issues/4117)).
  Smaller tables reach Spark as before. Your session's own
  `spark.sql.execution.arrow.localRelationThreshold` is restored after each
  table.

### A delete from a direct source no longer reads the whole stored input

On Polars and Spark, a refresh that deletes rows from a direct source's
stored input used to add up the whole input in the driver. It now
finds the deleted rows' matches with a filter on the engine and keeps
the other rows as they lie, so the driver holds only the change. On homelab, deleting 1,000 rows from
an 8,000,000-row input on Polars adds 138 MB to the driver's peak, down
from 1,058 MB
([#4125](https://github.com/AlexanderNenninger/sverify/issues/4125)).

On Polars, the store caps Polars's Parquet read-ahead at 4 row groups
(`POLARS_ROW_GROUP_PREFETCH_SIZE`) while it runs a query over its own
state, and puts back what was there after. A value you set yourself wins.
By default Polars reads ahead in proportion to the file, so a small
change's refresh held memory in proportion to the state
([polars-streaming-parquet-memory](../engines/polars/facts/polars-streaming-parquet-memory.json)).

### A delete from a direct source writes only the change

On Polars and Spark, a refresh that deletes rows from a direct source's
stored input no longer rewrites the rest of the input. The store checks
that the deleted rows are there and keeps the delete as a part of its own.
A view that reads the whole input then adds up only the rows equal to a
deleted one
([#4125](https://github.com/AlexanderNenninger/sverify/issues/4125)).

### A division by a nonzero constant proves under an engine's semantics

Under an engine's own semantics (`semantics="duckdb"`, `"polars"`, `"spark"`), a plan whose every division is by a nonzero constant, such as `amount / 100`, no longer leaves `on_division_by_zero` open: no division there is by zero, and the meaning's `bases` names the option `"nonzero divisor"`. jaffle_shop's `stg_payments.not_null(amount)` is proved again, and the dbt demo proves 16 of its 36 tests ([#4130](https://github.com/AlexanderNenninger/sverify/issues/4130)).

### A view updated in place checks its new rows' dates and timestamps

On DuckDB, a view whose state is updated in place now refuses a refresh that would insert a date or timestamp outside 0001 to 9999 into it, as a view recomputed in full already did. Before, the rows reached the published view unchecked, and a later plan run on the pipeline's connection could compute a year past 9999 where the reference raises. A refused refresh changes nothing ([#4131](https://github.com/AlexanderNenninger/sverify/issues/4131)).

### An engine without a profile has no bound on its doubles

An engine with a dialect and no profile got a tested translation route even
where the plan computes doubles, which nothing bounds there. Its route is now
refused where a postcondition holds a double the plan computes, or where the
plan's rows depend on one (a filter, grouping key or sort on it, or a
projection that rounds, casts or compares it). Plans without computed doubles
keep their tested route
([#4171](https://github.com/AlexanderNenninger/sverify/issues/4171)).

A route that is not refused is also one the engine's SQL writer writes:
Snowflake's routes are refused, with the writer's reason, where its writer
refuses the plan.

### A timestamp moved past ±(2⁶³ − 2) microseconds raises

A timestamp plus or minus an interval or a count of microseconds now raises an overflow where the result is 2⁶³ − 1, −(2⁶³ − 1) or −2⁶³ microseconds from 1970, and where it subtracts −2⁶³ microseconds, as it already did past 64 bits. DuckDB, Polars and Spark give different answers at those counts. They are some 292,000 years from 1970, so an inferred precondition moves by one or two microseconds at most. The written SQL checks the new bound on Spark and DuckDB, and Polars reports its overflow issue there ([#4215](https://github.com/AlexanderNenninger/sverify/issues/4215)).

### `sverify[snowflake]` installs: the release publishes `sverify-snowflake`

- The Wheels workflow builds `sverify-snowflake` as a wheel per platform, with its
  checker, checks it in the `packages` job and uploads it from the `pypi-snowflake`
  environment with the other engine packages
  ([#4256](https://github.com/AlexanderNenninger/sverify/issues/4256)). Before, the
  extra pinned a package no release published.
- The package has no sdist: its checker builds against the repository's Lean
  project, which an sdist does not hold. Building from one now stops with a message
  that says so.

### The release pipeline publishes in order and refuses what is incomplete

- The nightly uploads its wheels before it moves the tag and rewrites the notes, takes
  only `nightly` and `nightly-<name>` as tags, refuses a release that is not a nightly's,
  and never replaces a newer build with an older one
  ([#4257](https://github.com/AlexanderNenninger/sverify/issues/4257)).
- Each publisher checks that every wheel and sdist of its packages is there before it
  uploads, a `v*` tag must name a release version, `published` keeps the notebooks of
  the newest release, and its README links the source folder of that release's tag
  ([#4258](https://github.com/AlexanderNenninger/sverify/issues/4258)).
- The docs site deploys only after a successful Wheels run, lists a release only when
  PyPI serves its sdist and every platform's wheel, refuses to replace a newer
  `docs-versions` snapshot, and a manual deploy runs only from main
  ([#4259](https://github.com/AlexanderNenninger/sverify/issues/4259)).

### Rewritten plans read back as the plan the checker proved

A rewrite that empties a filter the contract rules out leaves an empty `VALUES`
with no column types. The checker wrote it as `BIGINT`, so a `UNION ALL` whose
first branch was emptied read back with integer columns, and a double `SUM` or
`/` above it ran as an integer one
([#4260](https://github.com/AlexanderNenninger/sverify/issues/4260)). The writer
now types such a branch as the union's other branch, and the checker reads every
plan it builds back before it hands it on. A plan to run that doesn't read back
stays as written (`report.rewrites.gate == "written"`), and `--confirm` refuses
such a proposal.

A plan whose only outputs are a double `SUM`'s grouping keys, or a window's
input columns, is now determined at the exact level, as `zeros="exact"` reads it
([#4263](https://github.com/AlexanderNenninger/sverify/issues/4263)). An as-of join
with a tolerance is written as the engine's own join only in a plan without a
quantile above it, the plans its proof covers
([#4265](https://github.com/AlexanderNenninger/sverify/issues/4265)).

### The run-time check of an assumed overflow refuses open rows, as the margin check does

The check of an assumed overflow runs as a statement of its own. Where the plan
leaves rows open below the overflow (a `LIMIT` without a total order, or a pick
such as `ANY_VALUE` or `FIRST`) and the engine leaves them open too (Spark), the
check and the run may keep different rows, so a passing check said nothing about
the rows the run returned. Such a run is now refused before it starts, as one over
a margin check is. Order by a key that makes the order total, or verify with
`on_inferred="warn"` to run it with a warning. Below a
window over ties the rows are the same under every tie order, so the run warns
instead. The margin check also reads a pick as an open choice now
([#4261](https://github.com/AlexanderNenninger/sverify/issues/4261)).

### Snowflake's rows cite theorems that state their claims

Snowflake's integer `SUM` row cites a theorem that states the checked sum's
range and raise, and its `float_overflow` aggregates have rows of their own:
a double `SUM` is proved by `Shim.sum_unexplained`, and a variance or
covariance is now reported as tested, not proved
([#4264](https://github.com/AlexanderNenninger/sverify/issues/4264)).

### A report no longer vouches for what it did not check

- `Report.run` checks the postconditions a transform's `on_unproved="check"`
  left to the data on the run's result, and raises `PostconditionError`
  instead of returning a result that breaks one
  ([#4267](https://github.com/AlexanderNenninger/sverify/issues/4267)).
- `Report.check_inputs` refuses a report with no plan, such as one read back
  with `Report.from_json`, with a `ValueError`, and a report with a
  precondition it holds no check for, with a `PreconditionError`; both
  passed before ([#4268](https://github.com/AlexanderNenninger/sverify/issues/4268)).
- `Report.check_inputs` checks a precondition given as a function as
  `verify` read it, over the columns in the verified order: state the
  function captured and changed later, or a batch with its columns in
  another order, no longer changes what is checked
  ([#4325](https://github.com/AlexanderNenninger/sverify/issues/4325)).
- The report's JSON keeps the plan's bound on doubles (`lenses.bound`) and
  each postcondition's `robust` and `robust_on`, so a report read back
  compares doubles as the original does
  ([#4268](https://github.com/AlexanderNenninger/sverify/issues/4268)).
- `Events.queries` verifies a query against the schema its own run declares
  for each input, or, where it declares none, the schema the events up to
  that run give, not a later run's
  ([#4269](https://github.com/AlexanderNenninger/sverify/issues/4269)).

### sverify-dbt reports only what the check proved

These fixes stop sverify-dbt and the GitHub Action from reporting tests as
proved or passing when they are not
([#4270](https://github.com/AlexanderNenninger/sverify/issues/4270)):

- `CheckResult.to_dict()` without an exit now gives the exit
  `sverify-dbt check` returns, so a project with a contract error is no
  longer `"proved"`.
- `--memory-limit` now limits the DuckDB database sverify-dbt describes the
  models in. Running out of memory there exits 5 rather than refusing the
  model.
- The GitHub Action counts a selectors file only when this check wrote it,
  so a timed-out check no longer reports an earlier check's proved tests.
- The docs of `proved_tests` and of the package say which tests `dbt build`
  may skip: `skippable`, not every proved test.

### Sources, sinks, `asof_join` and `sv.sql` no longer drop data or error types

- A `Batch` refuses `deletes` unless its kind is `"changes"`, and refuses an
  unknown kind when it is built. An `"append"` or `"snapshot"` batch used to
  drop the deletes while its cursor moved past them
  ([#4271](https://github.com/AlexanderNenninger/sverify/issues/4271)).
- A `Sink` subclass that defines `committed()` and not `contract()` is
  refused when the class is defined. Nothing calls `committed()` since it
  became `contract(version=None)`, so such a sink wrote each state again
  after a restart. The `sverify.io` docs name `contract` now.
- `asof_join` keeps a column named `_asof_row` or `_asof_rank`: its own
  helper columns take names neither input has.
- `sv.sql` raises `PluginConflictError`, with its `plugin_conflict` code,
  when two installed plugins read the dialect, rather than a plain
  `ValueError`.

### The testing helpers compare every expected column and take `sv.equivalent()`

`sverify.testing` no longer passes a wrong expectation or crashes on an
observation ([#4272](https://github.com/AlexanderNenninger/sverify/issues/4272)):

- `assert_contract(expected=...)` fails when an expected row, given as a
  mapping, has a column the output lacks or lacks one it has, and names them.
  Before, extra keys were dropped and missing ones read as NULL.
- `assert_contract` and `assert_engines_agree` check a transform whose
  `ensures` holds `sv.equivalent()` against its other conditions, instead of
  raising `AttributeError`.

### ODCS import reads tolerant and filtered rules as what they state

`sverify.odcs` keeps a rule that lets rows fail out of the preconditions
([#4273](https://github.com/AlexanderNenninger/sverify/issues/4273)):

- A percentage threshold under 1 (`unit: percent`, `mustBeLessThan: 1`) reads
  as a `threshold`, proved by no row failing and never assumed of an input.
  Under one row still reads as none.
- A SQL rule reads as `rows_per` only in the exact shape `export` writes. A
  filter, a join, another table or `COUNT(column)` leaves it unread, with the
  reason.
- `export` writes `sv.unique()` of no column, at most one row, as a `rowCount`
  rule of at most 1, which reads back.
- A document that names a schema object, or one object's property, twice now
  raises, as does a `required`, `unique` or `primaryKey` that is not `true`
  or `false`. Before, the import paired one object's schema with the other's
  conditions, dropped a property's conditions, or read `"false"` as true
  ([#4354](https://github.com/AlexanderNenninger/sverify/issues/4354)).
- `{object}` and `{property}` inside a quoted value of a SQL rule stay as
  written; only the query's code has its placeholders filled in.
- Reading an ODCS YAML document uses libyaml's parser where PyYAML has it:
  the 68-object AdventureWorks example reads in 26 ms instead of 124 ms.

### `sverify check` keeps every target's failure

`sverify check` no longer loses a failure
([#4274](https://github.com/AlexanderNenninger/sverify/issues/4274)):

- A file that raises `SystemExit` while it's checked is an error of that
  target (exit 8). The other targets are still checked and reported.
- Each target imports its own neighbouring modules: two targets in two folders
  that each import a `local_contract.py` are checked against their own.
- `--fix --against-sink` compares the fixed file with its sinks, so a weakened
  contract still fails the check after a fix elsewhere in the file.

### Console lineage keeps JSON stdout clean, and an empty scope allows nothing

- `sverify refresh --format json --lineage console`, and any other machine
  format, writes OpenLineage events and the pipeline's own prints to stderr.
  Stdout holds the refresh's document alone
  ([#4275](https://github.com/AlexanderNenninger/sverify/issues/4275)).
- A credential configured with `writes = []` or `reads = []` may write or read
  nowhere, as `Storage(writes=[])` already meant. A sink writing with it is
  out of scope. `Resolver.scope` returns None for a scope the configuration
  omits and an empty tuple for an empty one; it returned an empty tuple for
  both.

### Snowflake checks its version on the connection a verified run uses

A verified run or node refresh on Snowflake reads the server's
`CURRENT_VERSION()` on the connection it runs on, a caller's or the package's
own, and refuses a version outside the profile's range before it loads a
table or runs the query (D70).
Before, the first run of a process skipped the check, since the version is
unknown until a connection opens
([#4276](https://github.com/AlexanderNenninger/sverify/issues/4276)).
`run(..., unverified=True)` still runs without it.

For engine packages: a `Runtime` whose version only a connection tells sets
`run_version`, which reads it on the connection a run uses.

### Plugins keep sverify's safeguards

- No plugin registers `portable`, or `reference`, its old name. A record
  of either name is skipped with a warning, without being loaded, so the
  portable semantics never reads a plugin's refusal hook
  ([#4277](https://github.com/AlexanderNenninger/sverify/issues/4277)).
- `Report.to_sql` with a writer that has no profile of its own calls its
  `Dialect.refuse_plan`, as a route does for the others.
- The Toy SQL engine template takes DuckDB's profile, its assumed settings
  and its refusals included, and overrides only the checker, the version
  and the translation.

### An engine profile's rerun claims are checked

- `#check_engine_profiles` checks the evidence of an engine profile's
  reruns as it checks its rows: a cited theorem must exist, and a tested or
  probed claim names the issue tracking its proof
  ([#4277](https://github.com/AlexanderNenninger/sverify/issues/4277)).

### Installing one engine leaves the others as they were

An engine package installed beside the others no longer changes how sverify
treats them ([#4278](https://github.com/AlexanderNenninger/sverify/issues/4278)):

- A sink records the engine version the routes read, a session's or the
  runtime's own, so an upgrade of an engine whose modules belong to another
  distribution is seen on resume.
- A guard an engine lists runs on it and on every engine that runs all guards;
  another engine listing the same guard takes nothing from DuckDB.
- Snowflake recognises a fired check in its own connector's errors only, so
  another engine's error that quotes a guard's text stays an error.
- An Ibis backend's SQL is read by the engine of the backend's name first; two
  engines that run on the backend's module are refused by name instead of
  failing with a `ValueError`.

### The engine plugin contract names what the core passes

For engine packages, `sverify.profiles.Runtime` now states what the core calls
it with ([#4279](https://github.com/AlexanderNenninger/sverify/issues/4279)):

- `run` and `run_tables` take the keyword `rows` (`"sequence"` or
  `"multiset"`), passed to a runner whose rows are Lean's order, which includes
  every runtime without a dialect. `run` also takes `unchecked` (the plan's
  marks) on an engine whose checker names a marks theorem.
- The tables object `Runtime.ibis()` returns takes `put(name, table, calendar)`
  and checks the listed date and timestamp columns' values.
- `Runtime.merge` may get an Arrow table for either operand, not only the
  store's state.

Nothing changes for sverify's own engines.

### Incremental store: four fixes from the store review

- A source whose old files were vacuumed and whose new snapshot is empty now
  empties the views reading it; they kept the deleted rows before
  ([#4294](https://github.com/AlexanderNenninger/sverify/issues/4294)).
- A sink that must be rewritten after a view retired time buckets, for
  example after another writer changed it, keeps the retired buckets and
  rewrites only the open ones. A view that reads the context (`ibis.now()`,
  `ibis.today()`) retires no buckets, as its sink is rewritten on every run
  ([#4302](https://github.com/AlexanderNenninger/sverify/issues/4302)).
- A source with an `on_violation` policy keeps every column in the store, so
  a row delivered again is still identical to the row held, even when no
  view reads some of its columns
  ([#4297](https://github.com/AlexanderNenninger/sverify/issues/4297)).
- A view with exact sums or averages of doubles finishes them from its exact
  state when it is recomputed from a snapshot and when `audit=True` checks
  it, as maintenance does; the audit no longer rejects a correct view
  ([#4295](https://github.com/AlexanderNenninger/sverify/issues/4295)).

### Sources with table-wide conditions are read whole

A source with a `unique`, `max_rows` or `arrives_within` precondition, or
with an `on_violation` policy, no longer gets the predicate a node's query
implies on it. Those conditions are decided on every row, and the skipped
files could hide a duplicate key or a late row. Before, a 2025 order could
be skipped and its 2026 twin published instead of both being set aside
([#4296](https://github.com/AlexanderNenninger/sverify/issues/4296)).

### Quarantine keeps every copy of a row set aside under two keys

A row that breaks two `unique` conditions set aside with `on_violation` now
keeps all its copies in the quarantine. Before, the second key's entry
replaced the first's, a copy was lost, and once the keys cleared the node
could drop a row the source still held
([#4298](https://github.com/AlexanderNenninger/sverify/issues/4298)).

### A semi join that reorders its columns keeps each value under its name

An incremental semi or anti join whose output reorders, drops or renames the
left input's columns, such as `l.semi_join(r, ...).select("b", "a")`, now
keeps each value under its own name. Before, the maintained rows carried the
left row in its original order under the new names
([#4299](https://github.com/AlexanderNenninger/sverify/issues/4299)).

### A restarted job binds the context again

A node whose view reads the context (`ibis.now()`, `ibis.today()`,
`CURRENT_TIMESTAMP`) no longer resumes the rows a previous run stored. A
restart with unchanged sources computed nothing new, so the sink got the
previous run's timestamp again. The view is now computed under the restart's
own binding, and the refresh says why
([#4300](https://github.com/AlexanderNenninger/sverify/issues/4300)).

### Nodes reading a clock-dependent stored node see each run

A node that reads a stored node in the same process, through a sink without
a source of its own such as `sink_from`, now gets every rewrite of a view
that reads the context (`ibis.now()`, `ibis.today()`). Before, the rewrite
kept its epoch, so the reader kept the first run's rows
([#4301](https://github.com/AlexanderNenninger/sverify/issues/4301)).

### A restart that can't resume keeps the final buckets

A job whose sink holds final time buckets (`arrives_within`) no longer
rebuilds over them when it can't resume from the sink. This covers a source
that no longer serves the recorded version, a source behind it, and a table
dropped and created again. The restart raises `ValueError`, says why it
could not resume and how to recover, and the sink keeps its rows. Before, it
computed the view from the current source and replaced the sink, which lost
buckets whose rows the source had expired. The sink's contract record has a
new optional field, `retention`, that names the bucket column, the last
final bucket, and how many rows of final buckets the source expired. Where
that count isn't 0, a restart that would compute the view again, after a
change of plan, of sverify or of the engine, is refused too; with no expiry
it computes the view again as before. A record without it, from an earlier release, can't show the
sink holds no final bucket, so such a restart is refused for a node that
drops buckets. A job that resumes takes its watermark at least as late as
the record's last final bucket needs, so deleting the source's latest rows
no longer reopens a final bucket
([#4303](https://github.com/AlexanderNenninger/sverify/issues/4303)).

### Upgrading keeps the final time buckets of a 0.11 sink

A node that drops its final time buckets (`arrives_within`), on a `DeltaSink` or
your own sink with `keeps_retired = True` that sverify 0.11 wrote, resumes with
those buckets as 0.11 computed them
([#4303](https://github.com/AlexanderNenninger/sverify/issues/4303)). A warning
at each refresh, `RetentionReport.unchecked_since` and
`retention.unchecked_since` in the sink's record say that the buckets aren't
checked against the fixes since.

The refresh raises a `ValueError` instead, and the sink keeps its rows, where:

- sverify 0.10.1 or earlier last wrote the sink;
- a fix is known to touch the plan: `abs`, a regular expression search, `log`
  with a base, or a variance, standard deviation, covariance or correlation;
- sverify reads the query into another plan since 0.11, such as a cast of an
  integer list to a narrower integer type, Ibis's `substr`, and in SQL a `DATE`
  plus or minus an `INTERVAL`, `date_trunc` of a `DATE` in a comparison, or
  `unnest` of a list whose elements have different types;
- a `where` on the source or a quarantining condition decides the rows;
- the source is a `from_query`, whose cursor 0.11 stored without its column;
- the engine or its version changed too, and the plan leaves a value open, such
  as a sum of doubles;
- the node dropped buckets under 0.11 and keeps every one now.

### Whole-table checks keep their view's retired buckets

A view whose `unique` or `max_rows` postcondition is checked at run time
(`on_unproved="check"`) no longer retires final time buckets. The check runs
on the view's state, and a retired bucket is only in the sink, so a check
could pass while the sink broke it. The retention report says why the view
keeps every bucket
([#4304](https://github.com/AlexanderNenninger/sverify/issues/4304)).

### A node keeps every bucket where a whole-output guarantee rests on the source as a whole

A node that drops final time buckets keeps them in its sink after the source
expires their rows. The buckets kept need not meet a precondition about the
whole source together, such as `max_rows`, so a guarantee about the whole
output proved from one, such as `max_rows` of the rollup, could break. Such a
node now keeps every bucket and applies the source's deletes as they are, and
the retention report says why. `unique` on the bucket and guarantees about
each row keep retention
([#4305](https://github.com/AlexanderNenninger/sverify/issues/4305)).

### `IcebergSource` refuses tables of format version 1

A format-v1 Iceberg table has no snapshot sequence numbers, so every
snapshot read as version 0 and a refresh missed the appends after the first.
`IcebergSource` now raises a `ValueError` that says how to upgrade the table
to format version 2
([#4307](https://github.com/AlexanderNenninger/sverify/issues/4307)).

### An Iceberg snapshot carries only the contract of the write it holds

`IcebergSource` read the facts of every snapshot from the table's current
contract, when every snapshot shared its plan. A snapshot written before a
restart that added a requirement, or a rollback to one, then claimed a
guarantee its rows broke. Each write now records its contract's digest in its
snapshot's summary, and a snapshot takes the contract with that digest from
the table's metadata, now or earlier. A rollback keeps the guarantees of the
write it returns to, and a snapshot whose contract's metadata is gone claims
none ([#4308](https://github.com/AlexanderNenninger/sverify/issues/4308)).
A snapshot written by sverify 0.11 or earlier names no digest, and its plan
and epoch decide, as before.

### Split keys compare by value across string, binary and decimal types

`run_sharded` checks that rows with equal split keys share a shard. Shards that
held one key column in two types the schema check accepts alike, such as
`string` and `large_string`, or `decimal(5,2)` and `decimal(12,2)`, had their
keys compared by type as well. An equal key on two shards then went
unnoticed, and a keyed `DISTINCT` could return it twice. `check_unique` raised
an Arrow schema error on such pieces
([#4309](https://github.com/AlexanderNenninger/sverify/issues/4309)).

### Polars reads a table's columns by name when it holds them in another order

The Polars engine matched a table's columns to the plan's by position when the
table was exactly as wide as the plan. A shard or input table with the same
columns in another order, which the schema check accepts by name, was read
with its values swapped. It is now read by name
([#4310](https://github.com/AlexanderNenninger/sverify/issues/4310)).

### A filter on a struct field no longer skips files by a column's bounds

A source filter on a nested field, such as `where="s.x = 'a'"`, no longer
uses the file statistics of a top-level column with the same last name
(`x`). Before, a file whose top-level `x` was `'z'` was skipped although its
struct field `s.x` matched
([#4311](https://github.com/AlexanderNenninger/sverify/issues/4311)).

### DuckDB helper columns no longer collide with a column named `n` or `rowid`

A DuckDB sink delete removed the wrong copies of rows in a table with a column
named `n`
([#4312](https://github.com/AlexanderNenninger/sverify/issues/4312)), and the
initial uniqueness check counted no duplicates of a key named `n`
([#4313](https://github.com/AlexanderNenninger/sverify/issues/4313)). Both now
use names no column can share. A table with a column named `rowid` shadowed
DuckDB's row number, so a plan that follows the row order could return the wrong rows of a
FETCH; the engine and the exported SQL (`to_sql` with `rows="sequence"`) now raise
`UnsupportedError`
([#4349](https://github.com/AlexanderNenninger/sverify/issues/4349)).

### The pipelines template's catalog starts from an empty folder

`scripts/lake.py catalog` now clears its `--out` folder before it writes the site, so switching `SVERIFY_CATALOG_DATA` to `none` no longer leaves the data files of an earlier site, or the pages of a removed table, for the pages workflow to publish ([#4316](https://github.com/AlexanderNenninger/sverify/issues/4316)). A published URL of an earlier snapshot stops answering with the next refresh.

The folder must be empty or an earlier catalog; any other folder in `--out` is refused and left as it is.

### The pipelines template's catalog shows only what a table's commit proves

The catalog listed a table's guarantees in the words of the latest
`sverify check`, which describes the code. After a refresh that failed, a
table's page could show a guarantee its stored rows broke. The page and the
table's JSON now take what is proved from the contract the table's last
commit recorded. The check's words remain for what each refresh checks
([#4317](https://github.com/AlexanderNenninger/sverify/issues/4317)).

### Incremental refreshes: fixes from the core review

- A source column named `__weight` is refused with a message; it used to fail inside the store with a duplicate field.
- A double column narrowed back to the pipeline's float must keep its value; Arrow rounded `0.1` or `1e300` without a word.
- A source whose columns were reordered refreshes; the snapshot diff raised.
- A first build of exact double sums refuses +inf and -inf in one group, as every update does.
- A frame or time bucket that reaches past the calendar's first or last day recomputes the view, where the refresh raised an `OverflowError`.
- A view that reads no column of its source (constants only) is maintained.
- `run_sharded` with a tolerance refuses a `HAVING` on a split double and a row with no bound, which it accepted.
- A refresh that fails after its commit is retried without applying the change twice, and a sink write conflict skips only where the other writer committed the same conditions over the same tables.

Part of [#4319](https://github.com/AlexanderNenninger/sverify/issues/4319).

### A Delta replace whose CHECK fails to commit keeps its rows

A native replace of a Delta sink commits the engine's files, then adds the
CHECK constraints the table lacks. When that second commit failed, sverify
removed the files the first commit had already put in the table, and every
read of the table then failed. It now removes the files only when their own
commit fails. The next refresh adds the CHECK
([#4320](https://github.com/AlexanderNenninger/sverify/issues/4320)).

### Incremental refreshes: Iceberg rollbacks

- A sink whose Iceberg source was rolled back is rewritten with the rows at the source's current version, where it kept the rows of the version the source gave up.
- A sink's write says why it replaced the table's rows, in `SinkWrite.cause` and in the refresh's JSON.
- An Iceberg source refuses to go back to a version before the one its reader holds, where the table still has that one; the change would have kept the newer rows.
- A rolled-back Iceberg sink reads the contract of the write its current snapshot holds, not the later write's.
- A replacement of an Iceberg sink's rows records the write on its append only, so the empty table between, rolled back to, is no write.

Part of [#4320](https://github.com/AlexanderNenninger/sverify/issues/4320).

### Restarts read sources from the right place

Restarting a job could resume over rows its source no longer holds, or
read rows its sink already had
([#4320](https://github.com/AlexanderNenninger/sverify/issues/4320)):

- When a recorded cursor no longer restores and the source's first read is
  empty, the job no longer resumes the sink's old rows. It recomputes.
- `from_query` records its cursor with its column, `{"on": ..., "value": ...}`.
  A job restarted with another `cursor_on` reads the whole table once.
  A sink written before this change also reads it once.
- A nanosecond cursor restores with its nanoseconds, so the last row is not
  read again.
- `from_query` refuses a row whose `cursor_on` is NULL: no later read
  returns it, and an all-NULL batch was read again on every refresh.
- `refresh(audit=True)` takes a `from_query` source whose `fn(None)`
  returns None.

### Incremental refreshes: engine stores

- A pipeline whose first view runs on Polars or Spark updates a later DuckDB view in place, where its refresh raised `NotImplementedError`.
- A retention view on Polars or Spark that falls back to recomputing refreshes, where it raised an `AttributeError`.
- DuckDB no longer attaches a Spark state whose parts it can't read.
- A view with no merge plan on a Spark cluster or Connect session is refused on its first refresh, also when it resumes from a sink, as every later refresh refuses it.
- Spark Connect sessions write state parts, where the write called `sparkContext`.
- A view keyed by a bucket of an instant's UTC wall clock recomputes the touched buckets over every row, where planning the range raised.
- Deleting from a sealed DuckDB input under a MIN or MAX view keeps the input's remaining rows in DuckDB, where it read them all into Arrow.

Part of [#4321](https://github.com/AlexanderNenninger/sverify/issues/4321).

### Engine stores keep the user's columns and find their files

- A sink skips a refresh only when its last commit read every source at the
  version this refresh reads, or later. Before, it compared the sum of the
  versions, and so skipped a state of other versions with the same sum.
- The Polars and Spark stores name their helper columns apart from the
  user's. A column named `__copy`, `__k0` or `__n` is no longer overwritten
  or dropped, and Spark checks a unique key named `count`.
- A state location whose path holds `[`, `*`, `?` or `{` is read as a path,
  not a pattern. Its parts no longer count as empty and get dropped.

Part of [#4321](https://github.com/AlexanderNenninger/sverify/issues/4321).

### Refreshes keep their state through more of what happens to a pipeline

- A view whose aggregate reads another relation through a scalar subquery is
  recomputed and diffed when that relation changes; touched groups left it
  stale ([#4322](https://github.com/AlexanderNenninger/sverify/issues/4322)).
- A process that reads a source that cannot restore never writes a sink at an
  epoch below another process's commit: it numbers its read above the record
  ([#4322](https://github.com/AlexanderNenninger/sverify/issues/4322)).
- A sink without a reader that skips its write because another writer is ahead
  no longer gives its own older rows to the nodes reading it; they raise
  until the process reaches that writer's state
  ([#4322](https://github.com/AlexanderNenninger/sverify/issues/4322)).
- After a first write whose acknowledgement was lost, the next refresh writes
  its change on that write rather than replacing the rows
  ([#4322](https://github.com/AlexanderNenninger/sverify/issues/4322)).
- A user column named as one of sverify's temporary columns
  (`__sverify_row`, `__sverify_old`, `__sverify_op`) no longer collides with
  it in DuckDB's weighted tables or Delta's Arrow merge; a semi or anti join
  whose side holds an unread struct column applies its changes; a watermark
  before the calendar's first day is none rather than an error after the
  sink's commit; and `arrives_within`'s bound on open buckets is counted in
  integers ([#4322](https://github.com/AlexanderNenninger/sverify/issues/4322)).

### An audited restart compares the stored rows with their recomputation

`refresh(audit=True)` on a node that resumed from its sink now compares the rows the sink stored with the node's recomputation on the tables the pipeline holds, before any batch, and raises `AuditError` where they differ. Before, a `from_query` source (or any `Source` with `restore`) read its table again as of the recorded cursor, so a row that arrived below the cursor while the job was down was in the restored table but not in the sink, and the audit reported the restart as "already committed". The error names the view and where its rows are stored, says nothing was written, and lists the causes in order: each restoring source with its `assumes`, a sink changed outside sverify, then sverify. Start the node on a new sink to read the sources again.

The comparison covers the buckets a node with retention still maintains, so a row that arrived late into a final bucket is not found. It runs once per node and process, costs one recomputation, and the stage's start line says `audit: matches recomputation`. A view resumed on another engine whose plan leaves a value open is not compared. An unaudited restart resumes as before ([#4323](https://github.com/AlexanderNenninger/sverify/issues/4323); [custom sources](how-to-custom-io.md#stating-what-a-source-assumes)).

### Iceberg credentials, `sink_from` and the pipelines template's exports

- A refresh that rereads the files of an unchanged Iceberg input in S3 uses the
  credentials of the table's latest load, not the ones the catalog gave when
  the files were first listed, which may have expired.
- `sink_from` doesn't call your function when an input changes but no row of
  the node's table does, such as a change the node filters out. The write
  reads `update`, with 0 rows written.
- The pipelines template no longer writes a Substrait plan whose verdict
  differs when read back. The check still fails.

Part of [#4323](https://github.com/AlexanderNenninger/sverify/issues/4323).

### Pipelines template: fixes from the Codex review

The pipelines template follows what the code does
([#4323](https://github.com/AlexanderNenninger/sverify/issues/4323)). An
unknown catalog data mode stops the run instead of publishing rows. A stored
node name that two nodes share shows no proof summary. A chart with a `NULL`
or numeric axis value no longer fails or sorts as text. A held run's alert
carries its explanation, and a failed publishing step no longer reads as
"sverify never ran".

### A refresh's report keeps what it did, and keeps the data out of its errors

These changes are part of [#4323](https://github.com/AlexanderNenninger/sverify/issues/4323):

- `sverify refresh --format json` lists the nodes a failed refresh had
  already written, which stay written.
- Each node's entry lists the credentials its stage used (`credentials`).
- Without `--examples`, an error raised outside sverify, such as a source's
  own, shows only its type, because its message may quote your data.
- The pipelines template's refresh fails when its preliminary check fails,
  and the alert names the check.
- The hint for an operation inside an AND or OR says why the guard doesn't
  protect it under the semantics in use.
- A Delta or Iceberg sink with `compact_every` counts its writes across
  processes: the count is kept in the sink's record (`Contract.writes`), so a
  job that runs once a day still compacts every `compact_every` writes.

### Ibis inputs: schemas and NULLs come from the plan

`verify` refuses a `tables=` schema that differs from the one the Ibis
expression reads, column order included, since conditions would name other
columns than the plan reads ([#4324](https://github.com/AlexanderNenninger/sverify/issues/4324)). `Report.output` types a
column non-NULL only where the checker proves it, and a composed
transformation's input is non-NULL only where its plan proves it: Ibis types
`lag()` of a non-NULL column as non-NULL ([#4326](https://github.com/AlexanderNenninger/sverify/issues/4326),
[#4327](https://github.com/AlexanderNenninger/sverify/issues/4327)). An expression that reads two tables of one name, such as
`orders` of two databases, is refused ([#4328](https://github.com/AlexanderNenninger/sverify/issues/4328)).

### A transform's proof and guarantees state what was verified

These fixes make a transform's cached proof, the guarantees it passes on, and
its checks on data state exactly what was verified:

- A condition given as a function was cached by the function alone. After the
  state it captured changed, a call reused the proof made under the old state
  and checked the data under the new one. The cache now holds the condition
  the function states over the input's schema, so a changed condition is
  proved again
  ([#4325](https://github.com/AlexanderNenninger/sverify/issues/4325)).
- A transform's guarantees, and the preconditions it assumes of its inputs,
  are now the conditions as proved. Before, a downstream transform evaluated
  a function condition again under whatever state it captured by then
  ([#4470](https://github.com/AlexanderNenninger/sverify/issues/4470)).
- A postcondition proved only up to what the observation ignores (floats
  within a tolerance) is no longer a guarantee. `on_unproved="check"` now
  checks it on the data, as the verdict already counted it unproved
  ([#4471](https://github.com/AlexanderNenninger/sverify/issues/4471)).
- The cache now keys a transform's proof by the semantics it is proved under,
  including each `sv.sql` step's. A portable proof is no longer reused for
  the same SQL read under DuckDB's semantics
  ([#4472](https://github.com/AlexanderNenninger/sverify/issues/4472)).

### The SQL lift reads seven more constructs as the engines compute them

- A qualified table such as `main.t` reads the input, also beside a CTE named `t` ([#4329](https://github.com/AlexanderNenninger/sverify/issues/4329)).
- `QUALIFY` filters before `DISTINCT`, `ORDER BY`, `LIMIT` and `OFFSET`, as DuckDB does; `DISTINCT ON` with `QUALIFY`, and an `ORDER BY` expression that is not an output column, are refused ([#4330](https://github.com/AlexanderNenninger/sverify/issues/4330)).
- Spark's `CROSS JOIN … ON` is the inner join, and a join modifier the lift doesn't read, such as DuckDB's `NEAREST`, is refused ([#4331](https://github.com/AlexanderNenninger/sverify/issues/4331)).
- Spark's `count(a, b)` is refused; write `count(*) FILTER (WHERE a IS NOT NULL AND b IS NOT NULL)` ([#4332](https://github.com/AlexanderNenninger/sverify/issues/4332)).
- Spark's bare `DECIMAL` is a `DECIMAL(10, 0)`, and `DECIMAL(p)` now lifts ([#4333](https://github.com/AlexanderNenninger/sverify/issues/4333)).
- A whole-day `DATE` arithmetic or `date_trunc` result is a `TIMESTAMP` wherever a function reads it: its hour of a NULL date is NULL, and `greatest`, `lag` and the like keep the timestamp ([#4334](https://github.com/AlexanderNenninger/sverify/issues/4334), [#4335](https://github.com/AlexanderNenninger/sverify/issues/4335)).
- `time_bucket` with a width of months writes a plan about ten times smaller.

### Ibis `nunique()` of a table

`nunique()` of a table of one column no longer counts NULL, as Ibis's SQL
counts `COUNT(DISTINCT x)` ([#4337](https://github.com/AlexanderNenninger/sverify/issues/4337)), and of more columns it
compares every column, also one no other part of the query reads
([#4336](https://github.com/AlexanderNenninger/sverify/issues/4336)).

### Ibis window functions: ranks inside expressions, and frames

`row_number()`, `rank()`, `dense_rank()` and `ntile()` count from 0 also
inside an expression, such as `row_number().over(...) == 0`
([#4338](https://github.com/AlexanderNenninger/sverify/issues/4338)), and `first(order_by=)` and `last(order_by=)` in a window
read the window's frame ([#4339](https://github.com/AlexanderNenninger/sverify/issues/4339)).

### Ibis: mixed operands compute as Ibis's SQL computes them

The Ibis producer compares a date with a timestamp as timestamps and a decimal
with a double as doubles, whichever side each is on ([#4340](https://github.com/AlexanderNenninger/sverify/issues/4340),
[#4341](https://github.com/AlexanderNenninger/sverify/issues/4341)). `nullif` of two decimals compares at their common scale ([#4343](https://github.com/AlexanderNenninger/sverify/issues/4343)).
`clip()` with a bound of a wider type or a larger decimal scale, a CASE of a
date and a timestamp that Ibis types a date, and `nullif` of a date and a
timestamp are refused ([#4344](https://github.com/AlexanderNenninger/sverify/issues/4344), [#4340](https://github.com/AlexanderNenninger/sverify/issues/4340)).

### Ibis operations whose DuckDB SQL leaves Ibis's declared type are listed in D74

The Ibis frontend follows the types Ibis declares. D74 now lists three
operations whose DuckDB SQL from Ibis computes at another type (rulings 465
and 466, [D74](decisions.md#d74-the-ibis-frontend-refines-ibis-on-duckdb)):

- Integer `+`, `-` and `*` of operands narrower than Ibis's result type: Ibis
  on DuckDB raises past the operands' width
  ([#4342](https://github.com/AlexanderNenninger/sverify/issues/4342)).
- `epoch_seconds` inside an expression: Ibis on DuckDB keeps the fraction of
  the second ([#4347](https://github.com/AlexanderNenninger/sverify/issues/4347)).
- A decimal `mean`: Ibis on DuckDB computes a double
  ([#4348](https://github.com/AlexanderNenninger/sverify/issues/4348)).

Plans and results don't change. [The Ibis frontend's table](portable-semantics.md#the-ibis-frontend)
gives the cast or truncation that makes each agree.

### Ibis: narrow integer casts and approximate quantiles

A cast of a double to an integer narrower than `int64` checks the target's
range: `try_cast` gives NULL and `cast` raises past it
([#4345](https://github.com/AlexanderNenninger/sverify/issues/4345)).
`approx_quantile` of several fractions is refused like that of one
([#4346](https://github.com/AlexanderNenninger/sverify/issues/4346)).

### Snowflake array results keep strings that contain `undefined`

The Snowflake runner turned `undefined` inside a string of a returned array
into `null` (`["x,undefined,y"]` became `["x,null,y"]`). It now replaces only
the bare `undefined` values Snowflake writes for NULL
([#4350](https://github.com/AlexanderNenninger/sverify/issues/4350)).

### A refused list index is shown as written

A refusal of `l[k]` or `list_extract(l, k)` showed the index SQLGlot had shifted, such as `[10, 20][CAST(1 AS INT) + 0]`. It now shows the index the query wrote ([#4351](https://github.com/AlexanderNenninger/sverify/issues/4351)).

### A QUALIFY name that is both an input column and an output alias is refused

DuckDB reads such a name in QUALIFY as the input column. The SQL lift read it as the output column, so `SELECT -a AS a FROM t QUALIFY row_number() OVER (ORDER BY t.a) = 1` kept the wrong row. When the two differ, the lift now refuses the query and asks for another alias. A name only an output column has still reads that column ([#4351](https://github.com/AlexanderNenninger/sverify/issues/4351)).

### SQL lift: Spark and T-SQL read as their engines do

The Spark and T-SQL lifts read these queries as Spark and the Fabric Warehouse do ([#4351](https://github.com/AlexanderNenninger/sverify/issues/4351)):

- Spark: a decimal literal is typed by its unscaled digits, so `0.` followed by 38 digits is a `DECIMAL(38, 38)` and no longer a `DOUBLE`. A nested `COALESCE` evaluates only the arguments it needs, and `CASE … END + 1` lifts.
- T-SQL: a nested simple `CASE` lifts. `-2147483648` is refused, since T-SQL reads it as a decimal, not an `int`. An output alias in `WHERE`, `GROUP BY` or `HAVING` is refused, since T-SQL does not bind it there.
- Spark with case-sensitive names: a CTE whose name matches a table's only in case is refused.

### SQL lift: types and values as the engine gives them

- `round(100)` and a literal negated in parentheses, such as `-(100)`, next to a `TINYINT` or `SMALLINT` column have DuckDB's type. `coalesce(100)` is the literal itself, so `coalesce(100) + tinyint_col` raises past 127, as DuckDB does.
- The key of a `JOIN … USING` or `NATURAL` join has the engine's type, on DuckDB and Spark: the left column's for an inner or `LEFT` join, the right column's for a `RIGHT` join. On Spark, a decimal key is now read, but with a `FULL` join in the chain it is still refused ([#3499](https://github.com/AlexanderNenninger/sverify/issues/3499)).
- A constant `DOUBLE` cast to a `DECIMAL` is computed in the plan where DuckDB's own cast rounds it.
- `UNPIVOT` over a source with a column list (`t AS s(b, a)`) renames the source's columns, not the output's, and its labels take a CTE's or subquery's declared names.
- Refused, where the lift read another value than the engine: a `DATE` column compared with a `TIMESTAMPTZ` constant, a `generate_series` bound cast to `TIMESTAMP(0)`, and on Spark a `USING` or `NATURAL` key the two sides spell in different cases.
- A comparison of decimals, or of a decimal and an integer, whose common type needs more than 38 digits is in `Report.dialect_differences` as `decimal_compare_cast`: DuckDB casts both sides and raises on a value that does not fit, and the plan compares the exact values.
- `AS export_state` is an ordinary alias, and a constant too large for its `DECIMAL` no longer ends the lift in a Python error.

Part of [#4351](https://github.com/AlexanderNenninger/sverify/issues/4351).

### SQL lift: six DuckDB forms lift

The SQL lift reads these DuckDB queries, which it used to refuse ([#4351](https://github.com/AlexanderNenninger/sverify/issues/4351)):

- `FETCH FIRST n ROWS ONLY` and `FETCH FIRST ROW ONLY`.
- `HAVING` without `GROUP BY` or an aggregate, which is one group of every row.
- `date_trunc` of a written `DATE`, such as `date_trunc('month', DATE '2024-03-05')`.
- A query in parentheses, and `TABLE t` on its own.
- A `SELECT DISTINCT` sorted by an expression of its output columns, such as `ORDER BY a + 1`.
- `ORDER BY ALL`, with its direction and NULL order.

### SQL lift: a RANGE offset past the key's type widens as in DuckDB

A window's `RANGE` frame with an integer offset that the `ORDER BY` key's type can't hold no longer raises on every row. DuckDB computes such a bound in the offset's own type (INTEGER, BIGINT or HUGEINT), and the lifted plan now raises only on the rows where DuckDB raises ([#4351](https://github.com/AlexanderNenninger/sverify/issues/4351)). A dialect whose engine casts the offset to the key's type, as Spark does, refuses such an offset.

### SQL lift: SQL DuckDB refuses is refused, and no Python errors escape

The SQL lift refuses what DuckDB refuses, and what the model cannot state, instead of lifting a meaning for it or failing later ([#4351](https://github.com/AlexanderNenninger/sverify/issues/4351)):

- `ORDER BY 'abc'`, a frame of `UNBOUNDED FOLLOWING` to a later row or of a row to `UNBOUNDED PRECEDING`, a window name defined twice, and a timestamp literal with a separator other than a space or `T` before its time are refused, as DuckDB refuses them.
- `time_bucket` of a width in days or less with an offset of months is refused. It ignored the months.
- A RANGE frame offset of a day or more over a `TIMESTAMPTZ` is refused. DuckDB adds days in the session's time zone, so the frame changes across a daylight saving change.
- `substring` with a length that is not a constant, and `GROUP BY ()` without an aggregate, are refused in the lift, with a hint, rather than by the checker.
- Date arithmetic in December 9999 and a date series that ends on 9999-12-31 lift. A date past year 9999 is refused, and a NULL string cast to `DECIMAL` lifts as NULL. Each raised a Python error before.

### SQL lift: DuckDB's `~` and `!~` lift

The SQL lift reads DuckDB's regular expression operators `~` and `!~` as `regexp_matches` and its negation, as DuckDB does ([#4351](https://github.com/AlexanderNenninger/sverify/issues/4351)). The lift used to refuse them because older SQLGlot releases read them as a full match ([SG-10](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/SG-10.json)). A Delta table's `regexp_like` CHECK constraint, which delta-rs stores as `~`, is now read as a fact.

### SQL steps find the tables a CTE reads, and aliases lift beside other inputs

- `sv.sql(query)` as a pipeline step finds a table that a CTE of the same name reads (`WITH orders AS (SELECT … FROM orders) …`), and resolves a CTE's name without case, as DuckDB does ([#4351](https://github.com/AlexanderNenninger/sverify/issues/4351)).
- The SQL lift no longer refuses an output alias in `WHERE`, `GROUP BY` or `HAVING` when its name is a column of another input, or `today` or `now`, the columns sverify supplies for `CURRENT_DATE` and `CURRENT_TIMESTAMP`. Only a column of the SELECT's own `FROM` clashes ([#4351](https://github.com/AlexanderNenninger/sverify/issues/4351)).

### SQL lift: seven more queries mean what DuckDB computes

The SQL lift no longer gives values DuckDB does not compute for these queries ([#4351](https://github.com/AlexanderNenninger/sverify/issues/4351)):

- A CTE named `sverify_context` is refused: it replaced the `CURRENT_DATE` and `CURRENT_TIMESTAMP` sverify supplies.
- A `USING`, `NATURAL`, `RIGHT` or `FULL` join after a comma join is refused. DuckDB joins it to the sources after the comma alone.
- An `UNNEST` inside a scalar subquery belongs to the subquery. It no longer multiplies or replaces the outer query's rows.
- `list_extract(l, (1))` reads the first element, and an index that is not a number written out is refused.
- `GROUP BY ALL` no longer groups by a constant select item, so an aggregate over no rows keeps its one row. An item whose only columns are a subquery's is refused.
- A unit of `date_trunc`, `date_diff`, `date_sub` or `date_part` read from a column is refused. It was read as the unit its name spells.
- `USING SAMPLE` and `TABLESAMPLE` are refused before a rewrite can drop them. A correlated subquery counted the rows its sample left out.

### Four ways a contract could be proved under the wrong assumptions

([#4352](https://github.com/AlexanderNenninger/sverify/issues/4352))

- An Ibis table named `sverify_context` is refused, as `tables=` already
  refused it. Before, the report left out the preconditions the proof assumed
  of it.
- A condition written as a function keeps every column in the plans. Before,
  a struct column no one named was left out, so `u[2]` read another column.
- `unique("a, b")` of one column no longer counts as `unique("a", "b")` when a
  transform's guarantee is matched to the next one's precondition.
- A decorated transform called again with a cast to another timestamp
  precision proves its own plan. Before, it reused the report of the first
  call, whose Ibis SQL is the same.

### D74 lists seven more places Ibis on DuckDB and the frontend part

([#4352](https://github.com/AlexanderNenninger/sverify/issues/4352), ruling 467)

- `round(x, d)` of a double at a tie of the double product: the frontend
  rounds it half away from zero (`2.675` to `2.68`), and DuckDB lets the exact
  product decide (`2.67`). `semantics="duckdb"` refuses these digits.
- `typeof` names the type Ibis declares (`INTEGER` for `s.length()`), on
  every engine.
- A decimal combined with a double returns the double; Ibis's `execute`
  rounds it to the decimal it declares.
- `corr` with `how="sample"`, an integer past 32 bits cast to an interval,
  and `as_timestamp("us")` give a value where Ibis on DuckDB raises.
- A negative window offset, `following=-1`, reads as the offset on the other
  side, as before. Ibis on DuckDB raises on it, and `preceding=(k, j)` runs on
  both.
- `first` and `last` with `include_null=False` over a window keep NULLs, as
  Ibis's SQL computes them ([IB-24](upstream/bugs/IB-24.json)).

### Ibis comparisons with float constants, `substr` and slices as DuckDB reads them

([#4352](https://github.com/AlexanderNenninger/sverify/issues/4352))

- An integer compared with a float constant in fixed-point form
  (`9007199254740992.0`) is compared exactly, as DuckDB compares the DECIMAL
  Ibis writes: `2**53 + 1 == 9007199254740992.0` is false. A constant Ibis
  writes with an exponent (`1e-05`) is a double, also next to a decimal.
- `substr` from a start that is still negative after adding the length
  counts from the end again: `"hello".substr(-10, 3)` is `"ell"`.
- A slice bound that is a NULL constant is omitted. A slice start from a
  column is refused, since Ibis on DuckDB reads a NULL start as 0.
- Refused: `contains(NULL)` of an array (NULL on DuckDB) and
  `join(how="cross")` with predicates.

### Ibis windows, intervals and logarithms that Ibis on DuckDB doesn't run

([#4352](https://github.com/AlexanderNenninger/sverify/issues/4352))

- `log(2.0)` and `log(10.0)` verify as `LN(x) / LN(b)`, as Ibis writes a
  float base. They failed in the checker before.
- An aggregate over an aggregate with `quantile([q1, q2])` verifies. It was
  refused as reading columns from outside its input.
- Refused, where Ibis on DuckDB raises or the plan read something else:
  `lag` and `lead` by an interval or a column's offset, an interval bound of
  a RANGE frame over a sort key that isn't a date or timestamp, a cast of an
  integer to an interval of weeks (use `n.as_interval("W")`), and `delta`
  with a unit from a column.

### `Report.output` states a decimal combined with a double as a double

([#4352](https://github.com/AlexanderNenninger/sverify/issues/4352))

- Ibis declares `d + f`, of a decimal `d` and a double `f`, as the decimal,
  while the plan computes the double that Ibis's DuckDB SQL computes.
  `Report.output` now states `float64` for these columns, the type the run
  returns: arithmetic, `coalesce`, `ifelse`, `greatest`, `abs` and `sum` of
  such a value. No plan or result changes.

### Verification releases its inputs, and tie keys name the right columns

([#4352](https://github.com/AlexanderNenninger/sverify/issues/4352))

- Verifying an Ibis expression over an in-memory table no longer keeps the
  table alive afterwards. Five verifications of 200,000-row tables used to
  hold 16 MB.
- A decorated transform's result is released when its caller drops it.
- `report.ties` names a key on a column whose name holds a comma (`g, h`)
  instead of failing.
- `report.ties` suggests a key of only the window's order columns when they
  come through a projection. Before, it named every column of the projection,
  and the key was then not suggested at all.

### Delta deletion vectors and constraints match exactly

- A Delta source applies a deletion vector only to its own file. Before, a vector for `a/x.parquet` could also delete rows of a file `x.parquet` at the table's root.
- A Delta sink no longer treats a stored constraint with a rounding cast, such as `x > CAST('16777217' AS REAL)`, as the same constraint as `x > 16777217`, so the obsolete one is replaced.

([#4354](https://github.com/AlexanderNenninger/sverify/issues/4354))

### A failed Flight read keeps its deletes, and sink records need a real format

- A `FlightSource` read that fails (for example, a batch that does not fit the source's schema) no longer loses the batches the log dropped. The next read deletes them, so their rows don't stay.
- A sink's contract record whose `format` is a Boolean, a fraction or below 1 is refused, as the Substrait reader already refuses it.

([#4354](https://github.com/AlexanderNenninger/sverify/issues/4354))

### Quarantine keeps a column named like its row index

A source with `on_violation="quarantine"` sets aside the right rows when the
data already has a column named `__sverify_qi`, in any case. The row index
`sverify` adds now takes a name no column has
([#4354](https://github.com/AlexanderNenninger/sverify/issues/4354)).

### Stricter reading of tolerances, OpenLineage events and plans

- `within` refuses a Boolean bound and a fractional `ulps`.
- The OpenLineage readers count an assertion as passed only when its `success` is `true`; a string `"false"` no longer reads as a pass. A JSON Lines file whose strings hold U+2028 now reads.
- A Substrait plan with a `precisionTime` finer than microseconds, or a decimal literal that is not base64, is refused, as the checker refuses it.
- A suggested condition on a column named like a Python keyword (`class`) is written `_['class']`.

([#4354](https://github.com/AlexanderNenninger/sverify/issues/4354))

### Input checks compare TIME, instant, interval and list columns

A table passed to a plan that reads a `TIME`, a UTC instant or a list column
was accepted whatever type the column had (a string for a `TIME`, for
example). The check now expects `time64` of the plan's unit, a timestamp of
that unit in UTC, an Arrow interval or duration for an interval, and a list
whose elements are read the same way
([#4355](https://github.com/AlexanderNenninger/sverify/issues/4355)).

### Polars refuses a window aggregate of a literal

Polars answered `SUM(2) OVER (...)`, and MIN, MAX and AVG of a constant, with
the frame's width, as for `COUNT(*)`. Only `COUNT` of a non-NULL constant is
the width now; the other aggregates of a literal raise `Unsupported`
([#4356](https://github.com/AlexanderNenninger/sverify/issues/4356)).

### Polars keeps the double cast in a window MIN and MAX

A window `MIN` or `MAX` of an integer column cast to double returned the
integers on Polars. It now returns the doubles
([#4356](https://github.com/AlexanderNenninger/sverify/issues/4356)).

### SQL refuses a decimal remainder with FLOOR or NULL-on-zero

The SQL writers wrote a decimal `modulus` as the truncated remainder with an
error on a zero divisor, whatever `division_type` and `on_division_by_zero`
the plan asked for: `-7 % 3` with `FLOOR` gave `-1` where `2` was meant. They
now refuse these options on a decimal remainder
([#4357](https://github.com/AlexanderNenninger/sverify/issues/4357)).

### The Snowflake runner refuses nanosecond timestamp inputs

The runner loaded a naive nanosecond timestamp column as `TIMESTAMP_NTZ(6)`,
so values one nanosecond apart became equal. It now raises `TypeError` for the
column, also inside a list
([#4358](https://github.com/AlexanderNenninger/sverify/issues/4358)).

### DuckDB refuses a plan in its input's row order while `preserve_insertion_order` is off

A plan that follows its input's row order numbers the copied rows with `rowid`. With `preserve_insertion_order` off, DuckDB's parallel insert numbers them in any order, so such a plan could follow another order than its input's. The run now raises `UnsupportedError`, which names the setting. Unordered plans still run, with the warning as before. ([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359))

### Engine docs and facts match the code

The DuckDB page now says that a settings mismatch refuses a run only where the
plan relies on the setting, and warns otherwise, and that conversions between
a naive timestamp and a UTC instant are written. `sverify.engines.plan.to_sql`
documents `finite="aggregates"` for a plan verified with `semantics="duckdb"`,
which keeps the aggregates' overflow check as a run does. Several engine facts
cite their current tests and code
([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359)).

### Polars sums a narrow integer VALUES column

`SUM` over a `VALUES` column of `SMALLINT` or `TINYINT` raised "unsupported
aggregate sum of Int16" on Polars. The integers widen to 64 bits
before the aggregate or a DECIMAL cast
([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359), U31).

### Polars repeats the empty string without building copies

`REPEAT('', 3000000000)` built a list of three billion empty strings on
Polars and ran out of memory. The empty string now repeats zero times, which
gives the same `''`
([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359), U24).

### Polars routing refuses LEVENSHTEIN

Routing listed `levenshtein` as running on Polars, whose translator always
refuses it. The dependency report and routing now name it as missing, as for
`md5` and `sha256`
([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359)).

### Polars ROWS frames with offsets near 2⁶³

A `ROWS ... N FOLLOWING` frame with `N` near 2⁶³ wrapped past the largest
position on Polars and returned NULLs or an out-of-bounds error. The offset is
now capped at 2⁶², which already reaches the end of any partition
([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359), U9).

### Polars reads more plans' types as the model does

On Polars:

- A decimal `%` with an integer literal now runs, because the literal counts its own digits (D79). A `FLOOR` remainder fits the declared type, and a scale-0 decimal divisor of up to 18 digits divides.
- A decimal division by zero gives NULL where it used to report an overflow.
- A negative `REPEAT` count gives `''`.
- A virtual table's empty or all-NULL column keeps its declared type, and its TIME values read as microseconds.
- A list of narrow integers widens to the plan's list of 64-bit integers.

([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359))

### A route refuses what its engine's writer or translator refuses

A route used to admit a plan by its function names, and the run refused it later. It now writes the plan for the engine, or translates it for Polars, without running it, and refuses it there with the writer's reason. Under `route="auto"`, such a plan goes to the next engine instead of failing at the run. The SQL that this check writes is kept, and a run with the same options reuses it.

For engine packages: `Runtime.refuse_plan` is new, an optional hook for an engine without a SQL dialect, and `Dialect.refuse_plan` dry-runs the writer by default. Both are part of plugin interface 19, which the next release ships. ([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359))

- Running a plan on Snowflake
  ([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359),
  [#4492](https://github.com/AlexanderNenninger/sverify/issues/4492)):
  - a result has the types the plan states: a decimal of scale 0 stays a
    decimal, where it became a 64-bit integer or failed, and a list keeps its
    element type when it is empty and its decimals' exact digits;
  - a table or column name with a double quote loads, and a qualified table
    name is read as it is loaded;
  - years before 1000 load on every platform;
  - a session whose `TIME_INPUT_FORMAT` isn't `AUTO` is refused where the plan
    relies on it, as for dates and timestamps.
- The error for an engine version outside a profile's range names one range per
  probed minor release, so it recommends no version the check rejects.

### Negated `DECIMAL(37, 37)` values keep their last digit on Spark

On Spark, `-x` and `abs(x)` of a `DECIMAL(37, 37)` lost the last decimal
place, or raised for values near 1, in a plan that `verify` had proved. For
example, `-x` of `5E-37` returned `-1.0E-36`. Both are exact now. Other decimal
types weren't affected ([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359)).

### Spark runs SUBSTRING with a start or length past INT

Spark's `substring` takes INT arguments, and a BIGINT past that range raised
`CAST_OVERFLOW` where the plan was verified (`substring(s, 3000000000, 2)`).
Both arguments are cut to the INT range, which no string reaches
([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359), U25).

### Written SQL keeps decimal remainders exact and the overflow check without guards

- A decimal `%` by an integer literal is now written with the literal as a decimal of its own digits. DuckDB computed `DECIMAL % BIGINT` in DOUBLE, and lost digits.
- SQL written with guards off now keeps the overflow-to-infinity check that `finite` asks for.
- NTILE of more than 2,147,483,647 buckets is refused only on Spark, whose NTILE takes an INT.

([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359))

### sverify-dbt and an overridden table materialization

Where your project overrides the `table` or `incremental` materialization, a contract no longer fixes the column order of the built table (a model whose contract orders its columns differently is refused), and its `not_null` constraints are no guarantee. sverify-dbt also reads `dbt_project.yml` once per run.

### The dbt replay counts a proof beside a test dbt did not run as unsound

A replay that records a proved test whose dbt status is `skipped`, or that has no result in dbt's run, now marks it `unsound`, as for a test that fails: the ledger holds no evidence that dbt checked it. CI's replay step fails on it ([#4360](https://github.com/AlexanderNenninger/sverify/issues/4360), V18).

### A list cast narrows each element, and a date plus a day count runs

A cast of `array<int64>` to `array<int8>` kept elements out of range, such as
300, where DuckDB raises. Each element now narrows as the scalar cast does
([#4382](https://github.com/AlexanderNenninger/sverify/issues/4382)).

For `d + n.as_interval("D")`, the precondition sverify inferred left `n` only
the value 0, so a run refused rows such as `n = 2`. The inferred precondition
now admits them ([#4383](https://github.com/AlexanderNenninger/sverify/issues/4383)).

### A restarted job checks a new guarantee on its stored rows

A node writing to a sink that keeps final buckets, restarted with a guarantee
the sink's record lacks, resumed over stored rows that may break it, and the
next write failed inside the table format. The restart now checks each such
guarantee against the stored rows and raises `PostconditionError` naming the
row ([#4421](https://github.com/AlexanderNenninger/sverify/issues/4421)).

### The arrival check counts every copy of a row

A batch that deletes two identical rows carries them as one entry of
weight -2. The refresh report counted it as one expired row, and late rows
and NULL times were undercounted the same way. Each count now adds up the
copies
([#4423](https://github.com/AlexanderNenninger/sverify/issues/4423)).

### A recompute keeps the bucket state bounded

A view with `arrives_within` and sums or counts keeps a state per group.
When a source served a whole snapshot, the view recomputed every group,
final buckets included, and kept them until the watermark next moved. The
recompute now drops the final buckets as the refresh does, and the retention
report's `rows` counts the state per group too
([#4424](https://github.com/AlexanderNenninger/sverify/issues/4424)).

### A window function over distinct values is refused

([#4438](https://github.com/AlexanderNenninger/sverify/issues/4438))

- In a Substrait plan of your own, the checker read a window sum over distinct
  values as a sum over all of them: the reader rebuilt the window's measure
  without its invocation. It now refuses a window function with
  `AGGREGATION_INVOCATION_DISTINCT`, and an unknown invocation, as it refuses
  them in an aggregate.

### An expression over a window reads the window's result type

([#4439](https://github.com/AlexanderNenninger/sverify/issues/4439))

- In a Substrait plan of your own, a cast of a decimal window average to an
  integer read the average at its `SUM`'s scale, and could give a far too
  large value.
- A cast of `LAG(c)` over a named table was refused as a cast from an
  unknown type.

### A decimal cast to FLOAT (fp32) is refused

([#4440](https://github.com/AlexanderNenninger/sverify/issues/4440))

- The checker read a decimal column's cast to `FLOAT` as a cast to `DOUBLE`,
  so `DECIMAL(9, 0)` 16777219 stayed 16777219.0, which a `FLOAT` does not
  hold. It is now refused like every other cast to `FLOAT` of a value that is
  not one.

### The checker's `--raises` and `--assumed` see more of the plan

([#4441](https://github.com/AlexanderNenninger/sverify/issues/4441))

- `--raises` reports the domain error of a double `SUM`, `AVG` or variance
  that IEEE makes NaN from numbers, such as `+∞` and `-∞` in one group (D37).
  It returned the NaN.
- `--assumed` and `--may-raise` check the plan below a window. They stopped
  at the window.

### Constants mean what a column holding them means

([#4441](https://github.com/AlexanderNenninger/sverify/issues/4441))

- `-CAST(-128 AS TINYINT)` wraps, as `-x` of a `TINYINT` column holding -128
  does. It folded to 128 in a `TINYINT` column, and the plan was proved.
- `TRY_CAST(1000 AS TINYINT)` is NULL instead of a parse error.
- `CAST(-(2.5) AS BIGINT)` is -2 instead of a refusal.
- A constant integer cast to a timestamp outside the calendar (D32)
  overflows.

### `log(+∞, +∞)` is a domain error

([#4441](https://github.com/AlexanderNenninger/sverify/issues/4441))

- The logarithm of `+∞` to base `+∞` is `∞ / ∞`, a NaN no operation may
  create (D37). The reference now raises a domain error there, and the written
  SQL and Polars plans raise with it. They returned NaN.

- The checker refuses five kinds of malformed Substrait plan it used to misread
  ([#4441](https://github.com/AlexanderNenninger/sverify/issues/4441)):
  - an aggregate measure sorted by a column its input lacks;
  - a virtual-table decimal wider than its column's precision;
  - a filter or join condition that is not a boolean;
  - a `LAG` or `LEAD` whose default isn't of its column's type, or with more
    than three arguments;
  - `LAG`, `LEAD`, `FIRST_VALUE`, `LAST_VALUE` or `NTH_VALUE` with
    `IGNORE NULLS`.

- A `-0.0` among a double aggregate's values no longer hides its overflow to
  infinity from the assumed-issue check's reference (`--assumed`)
  ([#4441](https://github.com/AlexanderNenninger/sverify/issues/4441)).

- The checker reads four more shapes of Substrait plan correctly
  ([#4441](https://github.com/AlexanderNenninger/sverify/issues/4441)):
  - `IN` over decimals of different scales compares their values, where it gave
    NULL; `IN` of a decimal and a double is refused, as `=` is;
  - a black-box function checks the types of its constant arguments as it checks
    a column's: `list_sum([1.5, 2.5])` is refused, where it gave NULL;
  - a constant `arrow_cast`, which ignored the width of its target type, is
    refused, as it was over a column;
  - a window aggregate with `IGNORE NULLS` over a computed argument keeps it in
    the written plan.

### A regex repetition ends at an empty iteration, as in RE2

([#4441](https://github.com/AlexanderNenninger/sverify/issues/4441))

- `regexp_extract('ab', '(|a)?', 0)` is `''`, as DuckDB gives it. The
  checker's regex evaluator skipped the empty alternative and matched `a`.

- The model of `COVAR_*`, `CORR`, `VAR_*` and `STDDEV_*` on an engine allows a
  result of `-0.0` where it allows `0.0`. DuckDB and Polars return `-0.0` for a
  covariance whose products underflow
  ([#4441](https://github.com/AlexanderNenninger/sverify/issues/4441)).

### `DENSE_RANK` and `MODE` count the two zeros as one value

([#4441](https://github.com/AlexanderNenninger/sverify/issues/4441))

- `DENSE_RANK() OVER (ORDER BY x)` counted `-0.0` and `0.0` as two ranks, so
  the next value's rank was one too high. `RANK` already counted them as one.
- `MODE(x)` counted `-0.0` and `0.0` apart, so a value with fewer rows than
  the two zeros together could win.

### The report names the 64-bit limit on a window's decimal `SUM`

([#4441](https://github.com/AlexanderNenninger/sverify/issues/4441))

- sverify checks a window's decimal `SUM` at 64 bits of its unscaled value,
  where an aggregate's is checked at `DECIMAL(min(38, p + 10), s)`. The report
  and its hint now say so, with the running total refused at the column's
  scale, and [the SUM overflow section](portable-semantics.md#sum-overflow)
  states the limit. Until #4441's W9 lands, a high scale makes it reachable:
  at scale 10 a running total past about 9.2e8 is refused.

- Every checker mode that writes a plan (`--write`, `--write-sorts`,
  `--write-engine`) refuses a window measure whose filter the written plan
  can't carry; `--write` and `--write-sorts` used to drop it. A plan the
  checker wrote for DuckDB, with `IGNORE NULLS` on a window `FIRST`, now reads
  back ([#4441](https://github.com/AlexanderNenninger/sverify/issues/4441)).

### A metric that reads the whole table recomputes the view

An aggregate whose metric reads rows outside its group, such as a scalar
subquery over the source, was maintained group by group. The groups a batch
didn't touch kept stale values, and a touched group's value counted only
its own rows. Such a view now recomputes and diffs, and with
`arrives_within` it keeps every bucket. Its status says why
([#4465](https://github.com/AlexanderNenninger/sverify/issues/4465)).

### A postcondition that may raise is not proved

- sverify proves a postcondition only where evaluating it raises on no row
  the preconditions allow. `x + 1 > 0` was proved where `x` could be the
  largest BIGINT, though `x + 1` overflows there
  ([#4469](https://github.com/AlexanderNenninger/sverify/issues/4469)).
  Such a postcondition is now not proved, with the reason `"may_raise"`,
  and it no longer proves a precondition from table metadata.

### A SQL postcondition reads its columns in any case

A SQL postcondition that names an output column in another case, such as `A <= 0.1` for the output `a`, now reads that column. The route used to drop the name and skip the column's checks, so it could run a plan whose engine value breaks the proved bound ([#4473](https://github.com/AlexanderNenninger/sverify/issues/4473)). An unresolved name now counts as reading every column.

### A transform over an open choice upstream is not reported determined

A contracted transform is proved over a placeholder for each contracted input,
so a projection of a `LIMIT` that picks between tied rows was reported
determined, and its incremental view dropped the row order that keeps the
choice. The report now carries the choices its contracted inputs leave open
([#4474](https://github.com/AlexanderNenninger/sverify/issues/4474)).

### Timestamps outside the calendar are caught in nested columns and composed inputs

Dates and timestamps outside 0001–9999 are now caught in two more places
([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475)):

- `Connection.put` refuses a date or timestamp outside 0001–9999 inside a list
  or a struct, as it does in a plain column.
- A transform that reads another's result no longer takes its computed dates
  and timestamps to lie in that range. The producing transform has to prove
  it, or `on_unproved="check"` checks it on the data.
  A composition that was proved can now ask for that bound or check.
- A transform that reads a computed date or timestamp inside a list or a
  struct from another's result is refused with a `CompositionError`, since
  sverify cannot yet state the range of nested values. A list or struct
  column passed through as it was read composes as before.

### `Report.check_inputs` checks every input it needs

`Report.check_inputs` now checks more of the inputs its preconditions need
([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475)):

- It checks `non_overlapping` on the data, where it used to fail on every
  table. The count of violating rows includes each row of an overlapping
  pair, and each row whose bounds are out of order.
- The rows of a repeated NULL key appear in the uniqueness error.
- `references` between columns of two kinds of value, such as a decimal and a
  double, is refused when verifying, because the model's reference is value
  equality.

### The checker reads keys, column names and nanosecond timestamps as stated

- A key that names a column instead of giving its position is refused. It
  used to drop out, leaving the empty key, which says the table has at most
  one row ([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475)).
- Two plans that read one table under different column names are refused,
  as two that differ in types already were.
- A timestamp column's range follows its precision: a count of nanoseconds
  is bounded by its 64 bits, not by the microseconds' calendar.

### Conditions keep their numbers exact

([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475))

- `sv.approx` keeps an integer column's bounds exact. A zero tolerance at
  `2**53 + 1` no longer selects `2**53`.
- An `sv.approx` whose tolerance moves no bound, zero or below the doubles'
  spacing, is an exact comparison for the routes, as the comparison without
  `approx` is.
- `sv.threshold` accepts a comparison only where it holds both as doubles and
  as written: `<= -1e-400` is `<= -0.0` as a double, which a measure of 0
  meets.
- The contradiction hint compares a `DOUBLE` column with the double each
  literal rounds to, so `x >= 0.10000000000000001` and `x <= 0.1` are no
  contradiction.
- A duration finer than a microsecond, such as `"PT1.0000006S"`, is refused.
  It was rounded, up as often as down.

### Suggestions and hints match what the proof needs

- A suggested `not null` requirement for a postcondition that fails only on NULL
  is now a condition you can pass back to `verify` and read as JSON, where it was a
  bare Ibis expression.
  `Needed.sql` of such a suggestion is now the SQL (`"c" IS NOT NULL`), as its
  docstring says; it held the Ibis text.
- `Report.suggested_requires` no longer lists the clock's context table, which
  `verify` refuses by name.
- The hint for contradictory requirements says that the input is empty, and that
  an aggregate or an outer join still outputs rows.
- An inferred timestamp bound with microseconds shows them in its Ibis label.
  ([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475))

### Counterexamples respect the preconditions and the portable semantics

A counterexample now meets every table condition of `requires`: `max_rows`,
`rows_per`, `non_overlapping` and `arrives_within`, where it could show two
rows under a cap of one (#4475, #4502). The search drops a candidate on which
the portable semantics raises, since `Rel.eval` gives such a row a value that
the portable semantics does not (#4441). It also reports no repeated key when
the key holds a double, because Lean prints doubles with six decimals and two
distinct keys can read alike, and a computed timestamp beyond year 9999 shows
as its count, labelled `<out of calendar: N µs>`, instead of stopping verification with an
`OverflowError`.

### A nested date in a table read in place is checked against the calendar

A table an engine reads where it lies, with dates or timestamps inside a list
or a struct, is refused unless its Parquet statistics show those values lie
within 0001-01-01 to 9999-12-31. No engine checks nested values at its read,
and sverify takes a read value to lie in that range. Before, such a file could
prove a year of at most 9999 and return 10000
([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475)).

### An imported export proves what it carries

`Report.from_substrait` no longer takes the export's stored copy of the
checker's facts on trust ([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475)).
The precondition facts (keys, references, row caps, rows per key, ranges and
text facts) are derived again from the export's own preconditions, and a plan
among the stored facts never replaces the export's plans. An export whose plans
read a table under other column names than its contract, or whose precondition
has more than one output, is refused. An imported report that reads `now()` or
`today()` binds the context's one row when it runs, as the verified report does.
- The key postconditions of an imported export are proved at the columns
  the export states, not at positions its stored copy names.

### A transform checks the inputs it actually reads

A transform's inputs are checked against the tables it reads
([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475)):

- An input the function takes by default has its `requires` checked like a
  given one.
- An Ibis table taken before `Connection.put` replaced the table with another
  schema is refused, since its proof would rest on the old schema.
- A table format's metadata facts are dropped with the table, so a
  replacement never inherits them.
- A postcondition's `nullable` follows the facts the report keeps.

### A space inside a regular expression no longer counts as an ASCII fact

Sverify read a text fact such as "ASCII only" from the way you wrote a
precondition, ignoring every space. A pattern with a space in it, such as
`~_.s.re_search("[^\x00-\x7f] ")`, was then taken for the ASCII fact, though
it admits other texts. Spaces inside a string literal now count
([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475)).

### Retention keeps buckets that a flooring cast could reach

A bucket over an instant cast to a naive timestamp of seconds or
milliseconds, such as `ts.cast("timestamp(0)").bucket(...)`, reads the
floored time. Where a bucket edge falls between two whole seconds or
milliseconds, a late row could floor into a bucket that sverify had already
retired. Sverify now retires such buckets only when every edge is a whole
step, and otherwise says why it keeps them
([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475)).

### An inferred bound on a nullable column reads in Ibis as it does in SQL

On a column that may be NULL, sverify's inferred preconditions let NULL pass in SQL
(`"qty" IS NULL OR "qty" <> 0`), but the Ibis text of a report, a hint or a
`PreconditionError` read `(_.qty != 0)`. Pasted into `requires=`, that form rejects
the NULL rows the SQL form allows. The text now carries the NULL branch for every
kind of suggestion on a nullable column (comparisons, `!=`, text facts and
ranges): `_.qty.isnull() | (_.qty != 0)`. What sverify checks and proves is
unchanged; `Needed.label`, `Needed.code` and the messages that quote them show the new
text ([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475)).

### Spark: a RANGE frame over a narrow integer key no longer raises

Spark computes a `RANGE` frame's bounds in the `ORDER BY` key's own type. With a `TINYINT`, `SMALLINT` or `INT` key, an offset past that type raised `CAST_OVERFLOW` on every input, and an edge row overflowed where the plan's bound doesn't. The Spark writer now orders such a frame by the key as a `BIGINT`, so Spark gives DuckDB's frames ([#4486](https://github.com/AlexanderNenninger/sverify/issues/4486)).

### Polars and Spark scans keep the rows an equality delete does not reach

When consecutive files an equality delete does not apply to shared one read,
the engine had no file name for that run, and a row matching the delete's key
was dropped from every file of the run. Polars scans also lost rows when every
requested column was missing from a file or came from a partition value: the
file's rows collapsed to one. Both keep their rows now
([#4488](https://github.com/AlexanderNenninger/sverify/issues/4488),
[#4489](https://github.com/AlexanderNenninger/sverify/issues/4489)).

### DuckDB reads a widened input at the declared width

A `float32` column for a plan that declares `double` (and a narrower integer
column for a wider declared one) was accepted and registered as it is, so
DuckDB added two FLOAT columns in single precision: `a + b > a` was false for
16777216 and 1. The run casts such columns to the declared type
([#4490](https://github.com/AlexanderNenninger/sverify/issues/4490)).

### Spark: a regular expression search matches as on the other engines

On Spark, a regular expression search (`regexp_matches`, Ibis's `re_search`) now uses the same rewrite as extract and replace. Before, `x$` matched `'x\n'` and `^.$` rejected a lone `'\r'`, following Java's rules instead of the portable ones ([#4491](https://github.com/AlexanderNenninger/sverify/issues/4491)).

A sink written on Spark by a build before this fix may hold such rows. The fix is recorded in the plan digest, so every stored sink, on every engine, recomputes once at its next refresh, which names #4491 as the reason. Sinks that may hold the only copy of their rows are the exception (#5136, #5137) ([#4991](https://github.com/AlexanderNenninger/sverify/issues/4991)).

### Engine plans find escaped aggregate keys

A plan whose JSON spells a relation key with a `\u` escape gets its engine's aggregate shims, as the same plan written plainly does. `to_sql`'s `deterministic` is now documented as covering sorts as well as windows ([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492)).

### Field names are names on every engine

Polars and Spark read a field name whole. A Polars table with a field called `*` or
`^x$`, and a Spark table or native scan with a field containing a dot or a backtick,
were read as a wildcard, a regular expression or a path: columns were dropped or the
run failed. DuckDB refuses what it would read as another name: an Arrow table with
two fields that differ only in ASCII case (`a` and `A`, which it gave the first one's
values), and a plan that reads a qualified table name such as `s.t`, which it looked
up as a schema and a table
([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492)).

### Guarded SQL raises on a window sum or quantile between infinities

A window `SUM` or `AVG` whose frame holds both `+∞` and `-∞` now raises a domain error in the written SQL and on Polars, as the grouped aggregate already did. DuckDB's `quantile_cont` between `-∞` and `+∞` now raises even when another value in the group is NaN ([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492)).

### Polars reads a narrower decimal column

Polars reads a decimal column of a smaller precision than the plan declares, at the same scale, also inside a list. It refused such a column, which the input check accepts. ([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492))

### Value functions over RANGE frames follow the window's arrangement of ties

Under `rows="sequence"`, and under `rows="multiset"` beside a function that reads the order of ties, `FIRST_VALUE` over a running RANGE frame (from `UNBOUNDED PRECEDING` to the current row or later) is written over the same order as `ROW_NUMBER` beside it. Other cases are refused, with a hint to use a ROWS frame or keys that are unique together:
- `LAST_VALUE` or `NTH_VALUE` over a RANGE frame whose keys can tie.
- `FIRST_VALUE` that ignores NULLs, over such a frame.

On Spark, `string_agg` over such a RANGE frame is refused there too, since Spark joins tied rows in its own order. Engines picked among tied rows in their own order there ([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492)).

### Scans keep their rows and refuse the names they read by

An equality delete on a DuckDB scan matches the values the scan's rows have: a partition column's value comes from the table's partitions, and a column read by its physical name from the file. Before, both raised a binder error. A Polars or Spark scan of a table with a column named `__sverify_file`, `__sverify_pos` or `__sverify_hit` is refused, where it overwrote the column. Polars reads files with different physical types of one column in separate runs, and its incremental store reads column names whole, not as wildcards or regular expressions ([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492)).

### Snowflake checks a timestamp plus an interval

The Snowflake SQL for a timestamp plus or minus an interval now raises past ±(2⁶³ − 2) microseconds, as the DuckDB and Spark SQL do ([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492)).

### Snowflake integer powers in linear size

The Snowflake SQL for an integer power with a constant exponent checks the base once against the range whose powers fit, then multiplies. The expression for `x ^ 12` drops from 14,083,110 characters to 191 ([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492)).

### Spark LIKE reads every escape

A LIKE pattern that escapes a character other than `%`, `_` or the backslash, such as `\a`, or a backslash before a newline, now runs on Spark and matches as on DuckDB. Spark used to raise `INVALID_FORMAT.ESC_IN_THE_MIDDLE` ([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492)).

### Spark runs read their own tables and refuse a session that changes the SQL's settings

On Spark, a run now reads each table through a view of its own, so a run beside it on the same session can no longer supply its rows (#4492). `sverify_spark.engine.run` and `run_df` refuse a session whose ANSI mode, timestamp type, time zone, case sensitivity or string-literal settings differ from `SPARK_CONF`, as a report's run already did.

### Spark: no variable substitution in the written SQL

sverify's Spark session now turns `spark.sql.variable.substitute` off, and a run on a session that has it on is refused. With it on, Spark replaced `${name}` inside a string literal with a setting's value: a string `'${spark.sql.session.timeZone}'` came back as `'UTC'` ([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492)).

### Written SQL reads only columns it defines

Three cases where written SQL read a column wrongly now run:
- A sorted top-N at the root under `rows="multiset"`.
- `COUNT(x)` beside `SUM(DISTINCT x)` on Spark.
- A variance beside a DISTINCT sum on Snowflake.

([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492))

### Guarded SQL checks text and time bounds as the reference does

Guarded SQL now raises for a `substring` offset outside `[-2³², 2³²)` even with a zero length or a literal start, and stays NULL for a NULL string. Four guards that raised where the reference gives a value now give it:
- `repeat` of a hugely negative count gives `''`.
- On Spark, `repeat('', n)` with a count past 2³¹ gives `''`.
- A `time_bucket` whose width is close to 2⁶³ microseconds gives its bucket.
- A NULL timestamp minus the least interval gives NULL.

([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492))

### Each transform's result keeps its own proof

- Two transforms that return their input as it is, applied to one source,
  each keep their own proof: a node's report is no longer the later
  transform's ([#4498](https://github.com/AlexanderNenninger/sverify/issues/4498)).
- A transform stacked on another (`@sv.transform` over `@sv.transform`) keeps
  and proves its own `requires` and `ensures`, which the inner transform's
  used to replace ([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).

### SQL is not written for a postcondition checked only on the data

`Report.to_sql` and `Node.to_sql` refuse a plan whose postconditions are
checked on the output data (`on_unproved="check"`) rather than proved. `run`
withholds the rows that break them, and the SQL carries no such check, so it
would return those rows
([#4500](https://github.com/AlexanderNenninger/sverify/issues/4500)).

### A node's SQL is its report's SQL

`Node.to_sql` wrote its plan apart from the report. A step that read
`CURRENT_DATE` gave SQL reading a `sverify_context` table it never bound,
and under `semantics="duckdb"` a double that overflows raised an error
where DuckDB gives infinity. The node now writes its plan as its report
does: the route's doubles, the tie-free windows and the context bound to
the engine's own clock
([#4501](https://github.com/AlexanderNenninger/sverify/issues/4501)).

### `sverify check` refuses what it cannot honour and leaves nothing behind

`sverify check` of a dbt project now refuses `--fix`, `--diff`, `--against-sink`,
`--require-proved`, the `.sql` options and a `:<node>` with a usage error,
instead of dropping them. `--memory-limit` takes a whole number and a unit
(`2GB`, `512MB`), which is what DuckDB and Spark both read: `1.5GB` and `512B`
are a usage error. `--timeout nan` is a usage error and `--timeout inf` has no
limit. A call of `main` puts `SVERIFY_MEMORY_LIMIT` and DuckDB's `memory_limit`
back as it found them, and a budget inside another leaves the outer one's timer
running. `--dialect ""` is no longer the default dialect, a schema file may name
`Orders` for `FROM orders`, a finding of a transform defined in another file has
no line, a transform with keyword-only parameters and declared `schemas` is
checked, and a `refresh()` from a worker thread is refused while `check` imports
the file (#4502).

### `sverify` reports a failed call in the format you asked for

`sverify check --format sarif`, `junit` or `github` now prints a call that
fails before the check (a missing file, a bad `--memory-limit`, a missing
`sverify-dbt`) as a finding in that format, as it does for several targets.
An argument error with `--format json` prints a JSON document, `explain` and
`refresh` take `text` and `json` only, and text output says `usage:` for a bad
memory limit. A malformed YAML schema file exits 2, as a malformed JSON one does, and a file the
pipeline itself opens and cannot find exits 8. A refresh stopped by an unproved
upstream node exits 1, and a transform that raised no longer gets a false
timeout finding. What a pipeline prints while `check` imports it goes
to stderr with `--format json`, `sarif`, `junit` or `github` (#4502).

### A check refuses only its own file's refresh

A `sverify.cli.discover` in one thread no longer refuses a `refresh` in a thread that was already
running. The refusal covers the checked file's own thread and the threads started
while it is checked (#4502).

### Conditions refuse arguments they cannot honour

`sv.approx` refuses a tolerance that is NaN or infinite, as `sv.within` does.
`sv.references(to=...)` takes a column of a named table, a list of them, or a
`(table, column or columns)` pair, and raises `TypeError` for anything else:
`to="ab"` used to read as table `a`, column `b`, and a triple raised
`ValueError`. The refusal for a column a condition names but the table lacks
now names that condition (`rows_per()`, `references()`, `non_overlapping()`),
where it always said `unique()` ([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).

### Contract calls check what they are given

These changes are part of [#4502](https://github.com/AlexanderNenninger/sverify/issues/4502):

- Each table passed through a transform's `*args` or `**kwargs` gets the
  preconditions `requires` states for that parameter, or for its keyword.
- `ContractedTransform(...)` refuses the options `sv.transform` refuses.
- `verify(counterexamples=-1)` raises, as `SVERIFY_COUNTEREXAMPLES=-1` does.
  A budget of one or two inputs now searches; it used to try none.
- `Report.run(unverified=True, reproducible=...)` refuses a plan whose rerun
  need not reproduce what you asked, as a refresh does.
- A report's postconditions (`Postcondition`) are frozen: a transform's
  report serves every call, so no caller can change it for the next one.

### Refreshes check postconditions where `check_engine` says; smaller node fixes

A refresh runs the data checks of a transform's unproved postconditions
(`on_unproved="check"`) on the engine the transform names with
`check_engine`, as a call does; they ran on the pipeline's engine (#4502). A
table condition such as `unique` on a table of your own Ibis backend now refuses
a named engine, as a row condition already did, where it ignored it. `Node.internal_plan` reads
`ibis.now()` and `ibis.today()` from the run's context, as verification does,
where it refused them. `Refresh["name"]` raises a `KeyError` that says so when
two nodes of the refresh share the name, where it returned the first.

### Observation lenses read nested values and match tolerant rows

`Lenses.equal` now applies `strings=` and `elements="multiset"` inside lists and structs, including `large_list`, and no longer raises on struct elements. `decimals="exact"` compares the scales of nested decimals. A multiset of rows with list or struct columns sorts by those columns too, so reordered rows compare equal. Under a float tolerance, rows pair by matching, so a perturbed double no longer swaps a valid pairing into a difference. The docstrings say what a plan's `bound` is: no part of the level, so `refines` doesn't read it ([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502), [#4537](https://github.com/AlexanderNenninger/sverify/issues/4537)).

### Plugin and proposer registries refuse what they can't resolve

Part of [#4502](https://github.com/AlexanderNenninger/sverify/issues/4502).

- `sverify.profiles.plugins()` is read-only. An edit to it raises `TypeError`.
- An engine whose name isn't lower case, or whose runtime is `local` with no
  `run`, is skipped with a `ProfilePluginWarning`.
- A session that two engines recognise raises `PluginConflictError`.
- `Runtime.credentials` defaults to a read-only mapping.
- A proposer entry point that doesn't load, or a name two packages register,
  warns and is left out, and asking for it by name raises
  `PluginConflictError`. The other proposers keep working.
- A rewrite proposer gets copies of the report's request.
- `--sv-engines=","` is a pytest usage error, where it skipped every test.
- A refused `sverify.sql.register` call adds nothing.

- Two `Report.run` calls on one connection, each binding its own parameters, take turns: before, the second run's binding could replace the first's while the first ran, or drop it ([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).
- `Connection.put` refuses a table out of the calendar without losing the table already under its name ([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).

### Forked processes, threads and the checker's memory cap

- A forked child that exits leaves its parent's local incremental state, and
  writes its own to a directory of its own. Threads that start the state at
  once share one directory
  ([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).
- A child forked while another thread runs DuckDB no longer blocks. It opens a
  new database, without the tables the parent's DuckDB holds.
- The counterexample search stops with `MemoryLimitError` when the checker goes
  over its memory cap, and the cap no longer stops a request for an earlier
  request's memory.

### `check --fix` writes valid code

`check --fix`, `--diff` and the SARIF fixes now place the conditions a proof needs without breaking the file (#4502).

- A `requires=` that unpacks another dict (`{**base}`) is left for you, since a key added after the unpacking would replace it.
- A dict with a trailing comma, and an empty or one-element tuple, keep valid syntax.
- A column whose name is no identifier is written as `_["my col"]`, and `from ibis import _` is added for it.
- Two transforms with one function name each get their own fix.
- `from ibis import _` goes above the first decorator that uses it and below a module docstring, and every fix carries it, so a SARIF fix applies alone.
- The edited file is parsed before it is written; an edit that would not parse is refused with a message.

### `threshold` refuses a comparison it cannot read, whatever the measure

`threshold(..., fails=["< 1.2.3"], none_failing=None, empty=None)` was accepted:
a NULL measure meets no comparison, so the number was never read. The numbers
of every comparison are now read first, and a malformed one raises
`ValueError: threshold: '1.2.3' is not a number`
([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).

### Messages and reports about `verify(params=)`

- The report lists only the parameter values that the query or a parameter's
  condition reads, not every value passed in `params`.
- The errors about a parameter in a postcondition or a table's condition no
  longer suggest binding it with `params=` alone, which binds the query only.
  Write the value in the condition
  ([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).

### A zero tolerance shows in the text of `within`

`str(within(abs=0.0))` was `within()`, which reads as no tolerance. It is now
`within(abs=0.0)`, as `Lenses` labels and reports show it
([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).

### `check --against-sink` and JUnit report a weakened sink contract

- `sverify check file.py:<transform> --against-sink` compared no stored node when the
  target named the transform and not the node's variable, and exited 0 on a sink whose
  committed contract the code no longer proves. A transform target now selects the nodes it built.
- `--format junit` showed such a node as a passing case with `failures="0"`, though the
  exit code was 1. The drift is now the failure of the node's case
  ([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).

### A relative tolerance no longer accepts values that overflow

`within(rel=...)` called two doubles of opposite sign near the largest double equal when
`rel` was above about 1.8, such as `1e308` and `-1e308` with `rel=1.9`: the gap and the
bound both overflowed to infinity. Sverify now compares them exactly where either
overflows ([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).

### Result equality compares what the columns hold

`equivalent().equal(a, b)` compared the values of two results and not the types of their
columns, so an integer column `[1, 0]` equalled a Boolean one `[True, False]`, and an
integer column a double one. Columns of another kind now differ, in words
(`column c: types int64 and bool`). Integer and string widths, and dictionaries, are one kind
([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).

### A schema file's `on`, `yes` and `no` are column names

`--schema` read a YAML file with PyYAML's YAML 1.1 rules, where an unquoted `on`, `yes`,
`no` or `off` is a Boolean. Two columns called `on` and `yes` became one column named
`True`, and the query was checked against the wrong schema. Only `true` and `false` are
Booleans now ([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).

### Guards stay NULL on NULL input, and a plan's raise always raises

A run-time check in DuckDB SQL now gives NULL where the value it checks is NULL, as the reference does and as Spark's SQL already did. A guard whose condition didn't exclude NULL used to raise there. A plan's own raise, and a lowered function's, now raises on a NULL input on DuckDB and Spark as the reference does, where Spark's SQL used to give NULL ([#4511](https://github.com/AlexanderNenninger/sverify/issues/4511)).

### sverify-dbt: proofs follow the relation dbt builds

sverify-dbt took three facts about a model's table from its SELECT, which
dbt does not build as written (#4518, #4526, #4527):

- A contract's constraints proved of an incremental model's SELECT, or
  declared on a view, no longer count as facts about the relation its readers
  see. A `unique` test on a view's column is a strict key downstream only
  where a `not_null` test or a proved constraint covers it.
- A table with an enforced contract has its columns in the contract's order,
  as dbt creates it. A schema test such as
  `expect_table_columns_to_match_ordered_list`, and a reader's positional
  column aliases, no longer follow the SELECT's order.
- A model that reads a snapshot is refused without `target/catalog.json`,
  since dbt adds columns to a snapshot that its YAML does not list.

### sverify-dbt's selector leaves out a test name shared with an unproved test

The selector written by `sverify-dbt check --selectors` names a test's fqn only when every test dbt would select by it is proved, so `dbt build --exclude selector:sverify_proved` no longer skips an unproved test of the same name ([#4519](https://github.com/AlexanderNenninger/sverify/issues/4519)).

### sverify-dbt refuses what it would have read wrongly

- A table read with `PIVOT`, `UNPIVOT`, a historical read or `TABLESAMPLE` is
  refused. The rewrite dropped the modifier, so a test could be proved on rows
  the model does not read
  ([#4520](https://github.com/AlexanderNenninger/sverify/issues/4520)).
- An enforced contract's columns are read in the order dbt creates the table
  in, the order of the contract, not the order of the model's `SELECT`
  ([#4526](https://github.com/AlexanderNenninger/sverify/issues/4526)).
- A snapshot is read only with its catalog: dbt adds columns to it, so the
  columns its YAML declares are not its table
  ([#4527](https://github.com/AlexanderNenninger/sverify/issues/4527)).

### sverify-dbt reads names as the engine does

- A table name in a model's compiled SQL reads a ref or source only when it spells that relation in full. A bare or partly qualified name, which the engine resolves in its default schema, is refused as no ref or source instead of reading a suffix match (#4521).
- A CTE is found whatever the case of the name that reads it, so a `t` that reads the CTE `T` no longer reads the source `t` (#4522).
- `expect_column_to_exist` on a `quote: true` column compares the name with its quotes, as the macro does, so a test that fails in dbt is no longer proved (#4529).

### sverify-dbt reads NULLs and rendered arguments as dbt does

- `dbt_expectations.expect_column_values_to_be_in_set` no longer lets a NULL pass: dbt's join reports it, so the condition is `c IN (...)` ([#4523](https://github.com/AlexanderNenninger/sverify/issues/4523)).
- A range bound that a row can make NULL (a column), and a NULL in an unquoted `accepted_values` list, no longer exclude rows that dbt's tests accept ([#4524](https://github.com/AlexanderNenninger/sverify/issues/4524)).
- A bare `var("x")`, `env_var`, `ref`, `source` or `doc` call, or a `{# #}` comment, in a test argument is refused like Jinja: dbt renders it, so its text is not the value tested ([#4525](https://github.com/AlexanderNenninger/sverify/issues/4525)).

### sverify-dbt reads a package's files from the package

A dependency's seed is typed from its own CSV, not from a file of the same path in your project, and a seed whose CSV cannot be read is no longer typed from a partial YAML. Findings on a dependency's model name its file under `dbt_packages/` ([#4528](https://github.com/AlexanderNenninger/sverify/issues/4528)).

### The check action compiles each dbt project to its own directory

- A dbt project that fails to compile now fails its own target with exit
  code 8, and the action checks the other targets and merges their SARIF. It
  stopped at the first failure before
  ([#4530](https://github.com/AlexanderNenninger/sverify/issues/4530)).
- The action compiles with `--full-refresh` into a directory of its own and
  checks that manifest, so an incremental model is checked and a configured
  `target-path` can't leave an obsolete manifest to check.

### sverify-dbt checks a test that names a column in another case

- A test or constraint naming `ID` on a model's column `id` is checked. It was
  skipped as naming no column, though DuckDB and Spark match names in any case
  ([#4530](https://github.com/AlexanderNenninger/sverify/issues/4530)).

### sverify-dbt reads more of a dbt project as dbt does

- A DuckDB source whose `external_location` is in its `config`, not only its
  `meta`, is typed from its files
  ([#4530](https://github.com/AlexanderNenninger/sverify/issues/4530)).
- Two relations that would share a generated table name, such as a model
  `dim_v2` and version 2 of `dim`, each get their own, so their reader is no
  longer refused.
- A test that stores its failures is never skipped from `dbt build`: skipped,
  it leaves its failure table as the last run wrote it.
- A `ref` that names a package or a version attaches a test to that relation,
  not to the first model of the name.

### sverify-dbt says why a foreign key to an ephemeral model is not assumed

- A `relationships` or `foreign_key` test whose parent is an ephemeral model is
  listed among the assumptions left out, with the reason: dbt inlines the
  parent, so there is no table to refer to
  ([#4530](https://github.com/AlexanderNenninger/sverify/issues/4530)).
- The incremental note says the check reads the SQL as compiled, and that a
  filter which does not read `{{ this }}` is seen only with
  `dbt compile --full-refresh`.

### sverify-dbt leaves the tests on an ephemeral model to dbt

- The note and the reason for a test on an ephemeral model said that dbt runs
  none. dbt runs it; sverify-dbt leaves it to dbt
  ([#4530](https://github.com/AlexanderNenninger/sverify/issues/4530)).

### sverify-dbt reads a foreign key's columns in any case

A `relationships` test whose `field` or column differs in case from the column of its table (`ID` for `id`, also quoted) is assumed again by the models that read both tables, as DuckDB and Spark read it. Before, the foreign key was left out as naming an unknown column ([#4530](https://github.com/AlexanderNenninger/sverify/issues/4530)).

### sverify-dbt reads a key and a suggestion comment as dbt does

A `unique` test whose column differs in case from the model's (`ID` for `id`) is checked and carries downstream as a key, as DuckDB and Spark read the name. A suggestion whose reason runs over several lines stays a comment, where its second line could end the comment and be read as YAML ([#4530](https://github.com/AlexanderNenninger/sverify/issues/4530), Q45 and Q73).

### sverify-dbt: fewer proofs from what the manifest leaves out

`sverify-dbt check` no longer excludes or assumes a test where dbt runs something else than the check reads ([#4530](https://github.com/AlexanderNenninger/sverify/issues/4530)):

- A project macro that overrides `get_test_sql`, `get_where_subquery`, `get_limit_subquery_sql` or the test materialization leaves every generic test unread.
- A model whose materialization the project or a package overrides keeps its tests in `dbt build`.
- A model that reads a source by its relation name, without `source()`, keeps its proved tests in `dbt build`, since a build of the model alone does not run the source's tests.
- A seed's `catalog.json` that lists other columns than its CSV, and a `column_types` key that differs in case from the CSV's column, no longer type the seed.
- Two inputs that differ only in letter case (`A.csv` and `a.csv`) refuse the model.
- An ephemeral model's enforced contract is listed as refused, and a singular test that reads no model is listed under the project's tests.
- A condition with types that do not compare, or a schema test with a malformed argument, skips that test and no longer ends the check.
- An empty `--selectors` file selects no model of the name `sverify_dbt_nothing_proved`.
- The GitHub Action compiles with `--full-refresh`.

### sverify-dbt's reports list project tests and keep model versions apart

- `sverify-dbt check --format github|sarif|junit` lists a test of no model, as a
  singular test, which already fails `--fail-on unproved`
  ([#4530](https://github.com/AlexanderNenninger/sverify/issues/4530)).
- A JUnit report names the suite of a model version by its unique id, so
  versions that share a name no longer overwrite each other, and
  `CheckResult["name"]` raises when several models share it.
- A selector file that can't be written is the one outcome of `--selectors`
  (exit 8, no JSON before it).
- `sverify-dbt suggest` quotes a relation or column name that plain YAML would
  read as something else (`on`, `1e3`, `a: b`), and puts a suggested
  `expression_is_true` on the table, where dbt_utils would prefix a column's
  name to it under a column.
- `--selectors` prints the number of tests the selector holds, not of tests
  proved.

### `sverify-dbt suggest` keeps a model's package and version

- A suggested test goes to the relation the model reads, so two packages'
  models of one name each get their own suggestion
  ([#4530](https://github.com/AlexanderNenninger/sverify/issues/4530)).
- A test for a versioned model or a relation of another package is written as
  a comment that says where it would go, not as YAML that could land on the
  wrong model.

### sverify-dbt reads a test's arguments as dbt's macro does

`sverify-dbt check` proved or assumed some tests as something other than what dbt runs. It now reads the column dbt's query names (`arguments: {column_name: …}` over the YAML column), a `relationships` or foreign-key parent from `to` or `pk_table_name` and not from the order of the test's dependencies, a `trim_whitespace` as the macro tests it, an upper bound of `strictly: true` as `ceil(max) - 1`, and a parent read through an ephemeral model. It refuses what dbt reads differently: a `column_name` that is an expression, a string where a list belongs, a value with a quote, an open end of `mutually_exclusive_ranges` that is no constant, a `fail_calc` other than `count(*)` and `count(1)` on a test with thresholds, thresholds on a test of column names, and it no longer takes a test with `limit: 0` to stop `dbt build`, since dbt keeps none of its failing rows ([#4530](https://github.com/AlexanderNenninger/sverify/issues/4530)).

### The command line, report and dbt pages state what the code does

A review of the docs against the code corrected the command line's guide and
docstrings (`check` runs the file's top-level code, `contract export` takes
no `--format`, a dbt project has no default `--timeout`, `discover` reads
Python files only), the report's docstrings (`Route`'s fields, the
issue kinds, the notes and the evidence lines), the dbt pages (the exit
codes, the conditions each test becomes, incremental models), the report
JSON's format number in the stability page (6), and the engine pages
(Spark runs through a session, not `sv.connect`) (#4537).

### Documentation: the portable semantics, rejections, coverage and teaching pages follow the code

The portable-semantics page now states what the SQL lift reads and refuses for casts, `TRY_CAST`, `ASOF` joins, `AT TIME ZONE`, month arithmetic and the Ibis producer's calendar functions of an instant. The what-sverify-proves, getting-started and guards pages say that `AND` and `OR` guards count in the frontends. The coverage page's legend and table heading say what the table measures, and the coverage-targets page's counts and marks follow the probes. The engine pages say that a shim's value is held by a theorem or by tests ([#4537](https://github.com/AlexanderNenninger/sverify/issues/4537)).

### Docs: the Spark page, the tour's notebooks and the Substrait export page follow the code

The Spark page states the double-to-decimal example, the `rows="sequence"` refusal and the decimal-division limits as the code has them. The tour's duplicate-payments rule now catches a pair in either id order. The notebooks' claims about Spark's division, casts and `POWER`, timestamp bounds, SCD joins, `max_rows`, Iceberg properties and `Report.verdict` match the checker. [How to export](how-to-export.md) lists every manifest key, says that `"annotate"` still wraps double operations, and says `upper` and `lower` are refused on ASCII text too. Part of [#4537](https://github.com/AlexanderNenninger/sverify/issues/4537).

### An outside change of a sink no longer costs it its final time buckets

If another writer changes rows of a `DeltaSink`, for example with an `UPDATE`, a `DELETE` or a
`RESTORE`, a restarted job can't resume from it. It replaced the sink from the current source
then, and lost final buckets whose rows the source had expired. It now raises a `ValueError` and
writes nothing if the sink's last record names final buckets, or if a release before 0.12 wrote
it and the node has an `arrives_within`. The table stays as the other writer left it. Write the
node to a new sink, and keep the old table for its final buckets. The new sink starts from what
the source holds, so delete rows from the source too if they must go for good. `OPTIMIZE` and
changes of table properties don't stop a job
([#4595](https://github.com/AlexanderNenninger/sverify/issues/4595)).

### `date_diff` with a computed unit is refused, not read as its first part

The SQL lift read `date_diff('m' || s, a, b)` as a count of minutes, the unit `'m'`, whatever `s` held. A unit other than a constant is now refused, as `date_trunc` already refused one ([#4598](https://github.com/AlexanderNenninger/sverify/issues/4598)).

### `list_extract` with a computed index is refused, not read one element too far

The SQL lift read `list_extract(l, CAST(1 AS INT))` as the second element. It now reads every index as `l[i]` does, so a computed index is refused, as `l[CAST(1 AS INT)]` already was ([#4598](https://github.com/AlexanderNenninger/sverify/issues/4598)).

### A FROM-first query that joins onto a series is refused, not read without its joins

The SQL lift dropped the joins of `FROM range(1) a, orders b SELECT …`, so the count came out wrong. It's now refused, as a FROM-first query with joins onto a plain table already was ([#4598](https://github.com/AlexanderNenninger/sverify/issues/4598)).

### A set operation's `ORDER BY 1` over repeated column names sorts by the first column

The SQL lift sorted `… UNION ALL … ORDER BY 1` by nothing when the select list repeated a column name, so `LIMIT` could keep the wrong row. The ordinal now names the column at that position, as in DuckDB ([#4598](https://github.com/AlexanderNenninger/sverify/issues/4598)).

### An UNNEST element read inside an expression has its list's type

`unnest([a, 0::DOUBLE]) = 9007199254740992` compared `a` as an integer, where DuckDB first casts every element to the list's type, DOUBLE. The SQL lift now reads such an element at the list's type ([#4598](https://github.com/AlexanderNenninger/sverify/issues/4598)).

### A DECIMAL cast of non-ASCII digits is refused

`CAST('١٢' AS DECIMAL(5,1))` was proved equal to 12, while DuckDB raises on any digits outside ASCII. The SQL lift now refuses such text ([#4599](https://github.com/AlexanderNenninger/sverify/issues/4599)).

### Spark: columns of two tables that differ only in case

The Spark SQL lift refused every query over inputs that had, say, `k` in one table and `K` in another. It now reads a column qualified with the table that has it, in that table's case, and refuses only a reference that could name either ([#4599](https://github.com/AlexanderNenninger/sverify/issues/4599)).

### Date and timestamp text DuckDB rejects is refused

The SQL lift read date and timestamp text with Python's `fromisoformat`, which also reads forms DuckDB rejects, such as `'2024-01-01x10:00:00'`, `'20240101'`, an hour alone or a week date. Casts and `generate_series` bounds now read only the forms DuckDB reads, and refuse the rest ([#4599](https://github.com/AlexanderNenninger/sverify/issues/4599)).

### Names in WHERE are read as the engine reads them

In a join, `SELECT l.a AS a … WHERE a > 0` lifted, though DuckDB and T-SQL raise on the ambiguous `a`. In Spark and Fabric SQL, an output alias in WHERE lifted, though their WHERE reads no alias. The SQL lift now refuses both, and asks to qualify the column or to write the aliased expression ([#4599](https://github.com/AlexanderNenninger/sverify/issues/4599)).

### Snowflake tells a fired check by the cast error alone

On Snowflake, a run-time check that fires is now recognised only from the error of the failed cast it writes: the cast's type, followed by the quoted check text. A connector error that merely quotes such text, about a value or about the SQL, stays an error rather than holding the node. A check that casts to a date or a timestamp is now recognised too; before, it read as a crash (#4605).

### A dialect's refusals hold wherever SQL is written

`Dialect.refuse_plan` now runs in the SQL writer, on the plan being written. Until now only the route check asked it, so some SQL was written for a plan its dialect refuses. That happened through `sverify.engines.plan.to_sql`, through `Node.to_sql` on a node without a report or with a fused stage, through `Report.to_sql(optimize=True)`, and through a dialect object passed under an installed engine's name. Each of these now raises `Unsupported`, with the dialect's reason (#4606).

### Input checks read a condition as `verify` read it

`Report.check_inputs` and a transform's input checks now read each requirement the same way the proof did. Before, they always read it under the portable semantics. Under `semantics="polars"`, `x % 2 != 1` is Polars's modulo, so a row with `x = -3` is refused: Polars gives `-3 % 2 = 1`, where the portable semantics gives -1. A SQL text condition is read as `verify` reads it too (#4623).

### A link is proved under the producer's observation

When a contracted transform reads another's output, its requirements on that input are now proved under the producer's observation (`sv.equivalent(...)`), no longer under the default one. A producer that guarantees its doubles only within a tolerance doesn't make `a <= 0.1` hold exactly downstream. That requirement is now unproved at the link, and checked on the data under `on_unproved="check"` (#4623).

### A precondition that reads a column by position constrains that column

A precondition written as `_[2] != 0` now constrains the column at position 2
of the input as declared. Before, sverify left unread columns out of the plans
it checks. When one of them came before position 2, `_[2]` read a later column,
and a plan could be accepted under a precondition on the wrong column (#4628).

### A window over ties that chooses rows is an open choice for the assumed check

A filter, a join's condition, a group key or a `DISTINCT` that reads a window
over ties, as `WHERE ROW_NUMBER() OVER (...) = 1` does, decides which rows reach
the operators above it, as a `LIMIT` does. On an engine whose rows are open
(Spark), the run-time check of an assumed overflow above such a window is now
refused before the run, as it is above a `LIMIT`: declare an order key unique,
order by a key that makes the order total, run on another engine, or verify with
`on_inferred="warn"`. On an engine that numbers the rows (DuckDB, Polars), the
run keeps the numbering where the check holds a `LIMIT`, a pick or such a window,
so the check and the run take the same rows. The refusal and the warning no
longer suggest `reproducible=`, which refuses such a plan before it runs
([#4629](https://github.com/AlexanderNenninger/sverify/issues/4629)).

An as-of join's match is such a window. On Spark, an as-of join below a value
the report assumes is now refused, with or without a tolerance, unless both
sides declare `(by, on)` unique. Declare `sv.unique(*by, on)` on both sides, or
run on DuckDB or Polars.

### Spark SQL reads window functions

`sv.sql(dialect="spark")` reads window functions: `row_number`, `rank`, `dense_rank`, `ntile`, `percent_rank`, `cume_dist`, `lag`, `lead`, the value functions, and `count`, `min`, `max` and double `sum` and `avg` over `ROWS` frames and `RANGE` frames without an offset ([#4637](https://github.com/AlexanderNenninger/sverify/issues/4637)). A window query Spark rejects when it analyses it, such as `lag` without an `ORDER BY`, is refused with that reason ([spark-window-analysis](../engines/spark/facts/spark-window-analysis.json)). `row_number`, `rank`, `dense_rank` and `ntile` are read as Spark's `INT`, proved when the table declares at most 2^31 - 1 rows with `sv.max_rows` ([#4676](https://github.com/AlexanderNenninger/sverify/issues/4676)). A `sum` or `avg` of integers or decimals over a window, and a `RANGE` frame with an offset, stay refused ([#3499](https://github.com/AlexanderNenninger/sverify/issues/3499)).

### A condition keeps the columns it reads

A contract's conditions are bound to the columns they read before sverify
leaves unread columns out of its plans. A positional condition such as
`_[2] > 0` binds once, over the table's declared schema, and a condition on a
column whose name has a space, such as `_["my s"].x > 0`, keeps that column:
it was left out and the condition failed to type-check (#4641).

### A transform proves again when the engines or the checker change

A `@transform` called again used to return the proof of its first call while
its inputs were unchanged, even after a new engine package was installed or
`SVERIFY_CHECKER` named another checker. Each call now proves under the
engines and the checker in use; an unchanged call still starts no checker
process, since the checker's answers stay cached by the request sent. Each
call also keeps its own report in `.report`: running one call's report no
longer changes another's
([#4641](https://github.com/AlexanderNenninger/sverify/issues/4641)).

- A run and a transform check each precondition on their inputs with the plan the checker proved them from, so the check and the proof read one condition ([#4641](https://github.com/AlexanderNenninger/sverify/issues/4641)).
- A transform now reports a plan `verify` refuses before a precondition its inputs break; a broken precondition still comes before an unproved postcondition ([#4641](https://github.com/AlexanderNenninger/sverify/issues/4641)).
- `Report.check_inputs` and `run` refuse a table a precondition reads that the connection lacks, a `references()` target included, before the run ([#4641](https://github.com/AlexanderNenninger/sverify/issues/4641)).

### `to_sql(optimize=True)` writes the plan its route runs

`Report.to_sql(optimize=True)` wrote the checker's rewrite on every route.
It now writes it only where `run` would run it, on the routes that rest on
the portable report, and writes the plan as written on a native or
re-checked route
([#4641](https://github.com/AlexanderNenninger/sverify/issues/4641)).

### The checker decides when the check of assumed preconditions runs on its own

The check of a report's assumed preconditions runs as a statement of its own.
Sverify now asks the checker whether that statement's plan is free of choices
(`assumed_check.standalone`), and where it is, the check runs on any engine
and the run drops its row numbering on DuckDB, even when the report is not
determined ([#4641](https://github.com/AlexanderNenninger/sverify/issues/4641)).

Where the checker finds a choice that sverify can't name, such as an open
measure like `QUANTILE_CONT` or a double group key below an assumed site, a
run on an engine whose rows are open (Spark) refuses the check, as it does a
`LIMIT` without a total order. Run on an engine that numbers its rows, or
with `on_inferred="warn"`.

- An incremental view checks its base tables, at registration and on every batch, with the plans the checker proved each transform's preconditions from ([#4641](https://github.com/AlexanderNenninger/sverify/issues/4641)).
- Under `on_violation="quarantine"`, a split stands only where those plans pass on the rows kept and find a broken precondition in every row set aside; a refresh whose split they contradict refuses, naming the table ([#4641](https://github.com/AlexanderNenninger/sverify/issues/4641)).

### A dialect's refusals hold on every path to an engine

Every way sverify writes SQL or runs a plan now passes one boundary that applies the dialect's refusals (`Dialect.refuse_plan`) to the plan it hands on. Before, `sverify.engines.run`, `sverify.engines.plan.to_sql`, `Node.to_sql` on a node without a report, input checks, an optimized plan, and a dialect object passed under an installed engine's name could write or run a plan the dialect refuses. Each now raises `UnsupportedError` with the dialect's reason (#4606, #4641).

`Report.check_inputs`, and `run` with `check_requires=True`, refuse a connection that lacks a table with preconditions to check, with a `PreconditionError` that names the table and its conditions. They used to pass it, so the preconditions on that table were never checked.

### A refresh holds where the portable semantics refuses an overflow

A refresh no longer commits `inf` for a SUM, AVG, VAR, STDDEV, COVAR or
CORR of finite doubles whose value leaves the range of doubles. Under the
portable semantics, and any semantics whose profile raises on such an
overflow, the node holds and commits nothing, as `Report.run` refuses the
batch. This covers every measure of the groups the batch touches, also one
the view doesn't read. An AVG of finite values stays finite, and a group
with an infinity among its values keeps it. Under `semantics="duckdb"`,
Polars's or Spark's, whose profiles give `inf`, the state keeps it, and a
refresh does with the batch what `Report.run` does.

A view whose reports assume a value stays finite where its maintained plan
may not compute that value, such as an `x * x` it drops, checks the
assumption on every row of its inputs on each refresh, and the refresh
summary says so. This covers the report of every transform the view is made
of. Where such a transform reads an input the same view computes, the view
checks the report of its whole query over the stored tables it reads.

sverify reserves `$` in table names for the tables a refresh makes (such as
`orders$delta`): a table whose name holds a `$` is refused when it is
registered (#4647).

### Refresh: an integer SUM past 64 bits holds the node on every engine

A view that keeps an integer `SUM` per group now multiplies and adds a batch's
values at 38 digits and narrows each group's sum back to `BIGINT`, so its
stored state is unchanged. A batch whose values pass 64 bits while the group's
sum fits now commits the right sum; before, DuckDB and Spark ended the refresh
in their own overflow errors, and Polars held the node. A group sum past 64
bits holds the node on DuckDB, Polars and Spark with the same text, "SUM
overflow; the batch breaks an assumed precondition, sum(x) fits 64 bits in
every group". Stores written before resume as they are
([#4665](https://github.com/AlexanderNenninger/sverify/issues/4665)).

### Spark: a decimal cast to an integer past its range is a run-time check

A cast of a decimal to `BIGINT` (or a narrower integer) on Spark is now
truncated at 38 digits and range-tested before the cast, as on DuckDB. A value
outside the integer's range fires the plan's own check, "CAST to a 64-bit
integer out of range", so a refresh holds the node instead of ending in
Spark's `CAST_OVERFLOW` error. Values in range are unchanged
([spark-decimal-trunc-wide](../engines/spark/facts/spark-decimal-trunc-wide.json),
[#4665](https://github.com/AlexanderNenninger/sverify/issues/4665)).

### Spark: GROUP BY ALL beside a column named all is refused

Where an input column or an output column's alias is named `all`, Spark reads `GROUP BY all` as a group by that column, and rejects the query when another selected column isn't grouped. The Spark SQL lift read it as `GROUP BY ALL`. It now refuses such a query, and one whose input columns it can't read by name, until it reads them. The Spark replay counts a query that Spark rejects when it parses or analyses it, and that the lift reads, as a disagreement ([#4667](https://github.com/AlexanderNenninger/sverify/issues/4667)).

### Spark: an ORDER BY beside a HAVING over a NATURAL JOIN is refused when Spark can't resolve it

Spark rejects an `ORDER BY` key such as `max(k)` or `1 + min(k)` in a grouped query over a `NATURAL JOIN` that has a `HAVING`. The SQL lift read some of these queries. It now refuses them as SQL Spark rejects. A grouped column, an output column's alias or a position still lifts ([#4667](https://github.com/AlexanderNenninger/sverify/issues/4667)).

### SQL the engines reject is refused

`sv.sql` refuses SQL that the engine rejects, where it read it before ([#4667](https://github.com/AlexanderNenninger/sverify/issues/4667)):

- On every dialect: a `WITH` that defines a name twice, and an integer `ORDER BY` key outside the select list's positions, such as `ORDER BY 0`.
- On Spark:
  - a suffixed literal past its type (`128Y`), a double past its range (`1E309`) and a decimal of more than 38 digits;
  - `IN ()`;
  - a CTE that reads a CTE defined after it;
  - `SELECT *` grouped by a position;
  - a `GROUP BY` over an alias that reads another alias;
  - a table alias that names fewer columns than the table has.

### Spark replay: settings set mid-file and three more run-time errors are judged

The Spark replay now reads a golden file's own `SET` statements, and skips the queries after one that puts a setting off what the Spark profile or the lift assumes, as it already did for a file's `--SET`. It also compares the model's raise with Spark's for `CAST_OVERFLOW`, `NUMERIC_VALUE_OUT_OF_RANGE` and `REMAINDER_BY_ZERO`, each with its engine fact ([#4667](https://github.com/AlexanderNenninger/sverify/issues/4667)).

### DuckDB and Polars keep the reference's tie order for a checked window

On DuckDB and Polars, a run that checks assumed issues keeps the reference's
row numbering whenever that check reads a window over ties, including a window
whose value is only a value, such as `LAG(x) * y`. The check and the run then
read the same tie order. The route's note says why the numbering stays: declare
the window's order key unique, or order by a key that includes one, to drop it.
Spark still warns
([#4672](https://github.com/AlexanderNenninger/sverify/issues/4672)).

### An as-of join with a key on its right side is deterministic

`sv.asof_join` with `(by, on)` declared unique on the right side alone now
gives a deterministic report: each left row matches one right row, whatever
order the left rows take
([#4675](https://github.com/AlexanderNenninger/sverify/issues/4675)). A key on
the left side is no longer needed. On Spark, such a join below a value the
report assumes, such as a `SUM` it can't bound, now runs, and its verdict
under `semantics="spark"` is proved with checks. The refusal without the
right key names that key as its way out.

### A declared row bound bounds the ranking functions

`ROW_NUMBER`, `RANK`, `DENSE_RANK` and `NTILE` are now at most the rows of
their window's input, so `sv.max_rows(n)` bounds them by `n`. A cast of a
rank to `INT` under `max_rows` below 2^31 is proved instead of left to a
check on the data, and so is a postcondition such as `rn <= n`
([#4676](https://github.com/AlexanderNenninger/sverify/issues/4676)).

### The secrets resolver refuses settings it used to ignore

The resolver raises an error for three settings that used to be accepted
without taking effect: options for the `env` and `file` backends, a Bao
`kv_version` other than 1 or 2, and a credential scope (`reads`, `writes`, or
`Storage(reads=, writes=)`) given as one string rather than a list of
prefixes ([#4733](https://github.com/AlexanderNenninger/sverify/issues/4733)).

### A decimal SUM or AVG keeps its state on Polars

- A view that keeps a state per group for a decimal `SUM` or `AVG` now
  refreshes on Polars after its first build. The state is held at its own
  type in every plan, where the second refresh stopped on a column type
  mismatch
  ([#4755](https://github.com/AlexanderNenninger/sverify/issues/4755)).

### A decimal SUM below 38 digits no longer reads the whole input

- A view kept per group whose decimal `SUM` or `AVG` has a state below 38
  digits (a column of 27 digits or fewer) takes no whole-input check on a
  refresh: the store adds each group's sum at 38 digits and holds the
  refresh where it leaves the state's type, naming the assumption as the
  report does. A first build and a recompute still check the whole input
  first ([#4756](https://github.com/AlexanderNenninger/sverify/issues/4756)).
- A refresh that recomputes such a view names that check in its summary.

### The hint for a rank out of range names the row cap

When a cast of `ROW_NUMBER`, `RANK`, `DENSE_RANK` or `NTILE` may be out of
range, the report's hint now says that the value is at most the rows its
window reads, and names the `sv.max_rows(n)` that proves it, such as
`sv.max_rows(2**31 - 1)` for a cast to `INTEGER`. It used to say that no bound
on an input column rules the failure out
([#4770](https://github.com/AlexanderNenninger/sverify/issues/4770)).

### A statistical aggregate that is NaN though no input is NaN raises

VAR, STDDEV, COVAR and CORR in written SQL raise where the engine's value is
NaN though no input is NaN, as a double SUM does. The portable semantics gives
no NaN there, and an engine's algorithm can overflow or underflow on the way
([#4863](https://github.com/AlexanderNenninger/sverify/issues/4863)).

### A refresh checks the contracts of the nodes it fuses

A refresh used to check only the contract of each node it writes or was asked for. A
node that is not written runs inside the next node's plan, and its contract went
unchecked: a pipeline whose middle node did not prove its `ensures` refreshed with
`status: proved`, and that node's plan reached the engine by no route. Every contract a
refresh computes is now held to the same rule, written or not: refused unless proved,
or run by the route `"unverified"` with `unverified=True` or `on_unproved="warn"`, which
names the transform. Its route to the engine and version range are checked as well,
and where the stage is stored, a rerun must reproduce the fused node's values exactly: a
fused double sum on an engine whose sums vary is refused, naming the node, until it is
written to a sink of its own. `sverify refresh` exits `not_proved` for such a
pipeline, as `sverify check` reports it. A precondition on a derived input that is not
proved now raises `UnverifiedRunError` rather than `ValueError`
([#4878](https://github.com/AlexanderNenninger/sverify/issues/4878)).

### One tutorial for engine plugins

[Build an engine plugin](build-an-engine-plugin.md) builds a package that gives sverify an engine, from its entry point to its tests: a SQL dialect, a runtime that reads a token as a `Secret`, and a profile. It replaces the pages "Add an engine from outside" and "Add a SQL dialect from outside". The fields of `ProfilePlugin`, `Profile`, `Runtime`, `Setting` and `SQLFrontEnd`, with what sverify checks around a front-end's lift, are now in the API reference, and CI installs the tutorial's package and runs its examples ([#4912](https://github.com/AlexanderNenninger/sverify/issues/4912)).

### The route `recheck` is gone

The route `recheck` was off for every engine and never applied, so it is removed:
`route="recheck"` raises `ValueError` as any unknown route does, and
`sverify.routes.recheck` is gone. A run takes `native`, `translated` or `transfer`
([upgrading](upgrading.md#from-011-to-012),
[#4916](https://github.com/AlexanderNenninger/sverify/issues/4916)).

### A route's class leaves out what the plan can't reach

An engine's route class no longer counts a dependency that the plan provably
never reaches, such as the NaN order of a `MIN` or `MAX` over values that hold
no double, unless the engine's writer still writes a shim for it. Seven
catalogue plans move from `shim` to `exact` on Polars. Each verdict lists these
dependencies under `unreached`, with the reason each one left the class or
why it stays, and names the theorem that covers them
([#4930](https://github.com/AlexanderNenninger/sverify/issues/4930)).

### Snowflake's lowering refuses the functions its writer never writes

The checker's Snowflake lowering no longer proves a translation for the
functions the Snowflake writer refuses: the elementary functions and `LOG(b, x)`,
`ROUND` half to even, `overflow` = `SILENT` or `SATURATE`, time zones, a date as
a timestamp, a timestamp's microseconds, a decimal's text, rounding and
widening, lists, `md5`, `sha256`, `regexp_extract`, `regexp_replace` and the
black boxes. It refuses them, as the writer does
([#4932](https://github.com/AlexanderNenninger/sverify/issues/4932)).

### A condition error says where each unreadable condition is

`ConditionError.failures` lists each condition `verify` cannot read with its side
(`requires` or `ensures`), its input table, its position in the list you gave and its
label, and the message names the side and table: `x > 0 (ensures): …`. Two failures with
one label each appear, where before the later replaced the earlier; `ConditionError.errors`
keeps one error per label. sverify-dbt drops only the conditions named, so an input's
condition with the same text as an unreadable model test stays assumed
([#4935](https://github.com/AlexanderNenninger/sverify/issues/4935)). A `references`
between columns whose types do not compare raises `sverify.errors.ConditionTypeError`, still
a `TypeError` ([#4945](https://github.com/AlexanderNenninger/sverify/issues/4945)).

### A refusal says why apart from what to do

`UnsupportedError.why` holds the reason a refusal gives, and `hint` what to do
instead, including the general exit (write the step in Ibis) where a refusal names no
rewrite of its own; the message is still `why; hint`. sverify-dbt words a refused model
from those two fields alone, so a refusal reads `sverify cannot check it: WITH RECURSIVE
is not supported yet (#320)` where it read `sverify cannot read WITH RECURSIVE yet (#320)`
([#4945](https://github.com/AlexanderNenninger/sverify/issues/4945)).

### `unproved` follows the verdict

`report.unproved` now lists a postcondition the checker proves that rests on what the
lenses ignore, as the verdict counts it, where it listed only the ones not proved. A
composition that fails for that reason names the condition, OpenLineage and ODCS no
longer call it proved, and the report's JSON, now format 7, writes it `fail` with rule
`lenses` where format 6 wrote it `pass`. `Report.from_json` reads both formats
([#4936](https://github.com/AlexanderNenninger/sverify/issues/4936),
[upgrading](upgrading.md#from-011-to-012)).

### A refresh's `reproducible=` adds to each sink's

`refresh(reproducible=...)` used to replace a stored node's sink's `reproducible=`, so a looser value let a rerun through that the sink refused. A stored node now meets both, and the refusal names the one it misses: "as its sink's reproducible asks" or "as refresh(reproducible=...) asks". A refusal under the sink's says to state the value on the sink ([#4937](https://github.com/AlexanderNenninger/sverify/issues/4937)).

### An immutable source builds a graph

- A source that takes no new attribute, such as a named tuple of `name`,
  `schema`, `latest`, `snapshot` and `changes`, builds a graph. sverify kept
  each source's node in an attribute it set on the source, which such a
  source refused; the graph keeps that map itself
  ([#4938](https://github.com/AlexanderNenninger/sverify/issues/4938)).

### The test helpers compare under the contract's observation

Where a contract states an observation (`sv.equivalent(...)` in `ensures`),
`assert_contract` compares the output with `expected` under it, and
`assert_engines_agree` compares the engines' outputs under it. Under
`rows="sequence"` the order counts. A plan that doesn't fix its rows' order is refused,
as a run's route refuses it. With `floats="exact"` doubles compare exactly, and with
the plan's doubles they compare within the plan's bound (twice it between two
engines). A contract that states no observation compares as before: as bags, doubles to
12 significant digits ([#4939](https://github.com/AlexanderNenninger/sverify/issues/4939)).

### sverify-dbt writes `skippable` for a proved test only

The JSON of `sverify-dbt check` set `skippable: true` on every test that did not have to run, a test it could not check included, so a tool that filtered on the flag could omit a test dbt must run. A test is `skippable` when it is proved and does not have to run, in `TestResult.skippable` and in the JSON ([#4940](https://github.com/AlexanderNenninger/sverify/issues/4940)).

A `TestResult` takes `must_run=True`, not `skippable=False`.

### One `sverify check` takes Python and SQL targets

`sverify check orders.py totals.sql --schema schema.yml` gives `--schema`, `--dialect` and `--semantics` to the `.sql` targets and checks the Python ones without them. A batch with no `.sql` target still rejects the flags ([#4941](https://github.com/AlexanderNenninger/sverify/issues/4941)).

### `transform.verify` takes its inputs by position or in `tables`

`ContractedTransform.verify(*inputs, tables=None, counterexamples=None)` takes inputs by
position or as one mapping by name, as `sv.verify` and `sv.sql` take theirs. An input given
by keyword raises a `TypeError` that names `tables=`. An input may be named
`counterexamples`, and the keyword stays the search budget. `verify()` with no input proves
the contract for the schemas the transform declares (`transform(schemas=)`), which is what
`sverify check` runs ([#4942](https://github.com/AlexanderNenninger/sverify/issues/4942)).

### `sv.verify` takes a SQL string in any installed dialect

`sv.verify(sql, dialect="spark", tables={"orders": {"id": "BIGINT"}})` proves a query in
that dialect, with the type names in `tables` read as the dialect names them. The report is
the one `sv.sql(sql, dialect="spark", tables=...)` gives over those tables. The default stays
DuckDB's, and a SQL condition in `requires` or `ensures` is DuckDB's SQL beside any query.

`verify` of an OpenLineage `Query` reads its inputs' types by the query's dialect too: a
DuckDB query's `TIMESTAMP` column has no zone, where it was read as Spark's instant.

In a schema for Spark, a bare `DECIMAL` is `DECIMAL(10, 0)`, as Spark reads it, where
`sverify check --dialect spark` and sverify-dbt read `DECIMAL(38, 18)`. `TIMESTAMP` stays
the type with a local time zone, and a refusal over it says that `TIMESTAMP_NTZ` is the one
without. sverify writes Spark's timestamp types as `TIMESTAMP_NTZ` and `TIMESTAMP_LTZ`
([#4943](https://github.com/AlexanderNenninger/sverify/issues/4943)).

### `--format json` is one compact document per line

`sverify check`, `refresh` and `explain` print one compact JSON document per line with `--format json`, for any number of targets. One target printed an indented document before. A reader of the whole output of one target keeps working, and one that looked for a `{` alone on a line reads the last line that is a JSON object instead ([upgrading](upgrading.md); [#4944](https://github.com/AlexanderNenninger/sverify/issues/4944)). The `pipelines` template's `scripts/lake.py` does.

### The report's JSON schema describes `context`

`report.schema.json` now describes the `context` key that `Report.to_json`
writes: the context columns the plan reads, with their types, and the last
run's values. The agent skill names the transform's `report` in place of an
internal function (#4946, #4950).

### Tolerances are named

`sv.approx` and `sv.within` take `abs`, `rel` and `ulps` by name only: a bare number
meant relative in `approx` and absolute in `within`
([#4948](https://github.com/AlexanderNenninger/sverify/issues/4948)).
`Lenses.checker_json`, the checker's own encoding, is private; the report's JSON is the
form to store ([#4955](https://github.com/AlexanderNenninger/sverify/issues/4955),
[upgrading](upgrading.md#from-011-to-012)).

### A saved report keeps the verdict under an engine's profile

The report's JSON keeps `Report.meaning`, the verdict under an engine's own profile,
with its bases and open options, so a report read back from JSON routes as the live
one; a report written before reads back without it. `Meaning.verdict`, a `Verdict`,
replaces `Meaning.proved` and `Meaning.with_checks`
([#4949](https://github.com/AlexanderNenninger/sverify/issues/4949),
[upgrading](upgrading.md#from-011-to-012)).

### A route suggests only a row cap that meets the tolerance

Where no row cap makes the plan's bound meet a tolerance, `Route.suggested` and the
report's JSON suggest nothing, in place of `max_rows(0)`, which is a condition of its own;
the refusal still says that no cap on the table meets it
([#4951](https://github.com/AlexanderNenninger/sverify/issues/4951)).

### `sverify.cli.budget` refuses a finite budget off the main thread

`budget` is the watchdog of a command-line entry point: it takes the process's alarm and ends the process when a block does not stop. Off the main thread it ran the block with no deadline and said nothing; it now raises `RuntimeError` for a finite budget, and a budget of 0 still runs anywhere. The docs say it is not for a library that embeds sverify ([#4952](https://github.com/AlexanderNenninger/sverify/issues/4952)).

### `run_sharded` refuses an observation it cannot keep, and takes no `sharded=`

`run_sharded` returns a bag of rows and decides only `floats`. A `reproducible=` that asks for `rows="sequence"` or any other component off its default now raises, where it was ignored. The `sharded=` parameter is gone: the split tables are the keys of the shard mappings ([#4953](https://github.com/AlexanderNenninger/sverify/issues/4953), ruling 506).

### `sverify.engines.run` always returns an Arrow table

`run` no longer takes `keep`, which returned the engine's own state handle (a resident DuckDB table, a lazy Polars or Spark frame) that nothing public consumes. The incremental store keeps its internal runner ([#4954](https://github.com/AlexanderNenninger/sverify/issues/4954)).

### `sverify check` runs sverify-dbt with its own interpreter

A dbt project in `sverify check` is checked by the `sverify-dbt` this interpreter imports, no longer the one first on `PATH`, which could be another release. Under `--format json`, a dbt check that leaves no JSON document agreeing with its exit status becomes an error document of its target, and the other targets still run ([#4957](https://github.com/AlexanderNenninger/sverify/issues/4957)).

### The JSON of `sverify check` writes an unbounded time budget as 0

`--timeout inf` (and `SVERIFY_TIMEOUT=inf`) put `Infinity` into the `budget.timeout` of `--format json`, which a strict JSON parser rejects. It now writes `0`, the value that turns the limit off ([#4958](https://github.com/AlexanderNenninger/sverify/issues/4958)).

### Export refuses an integer bound a double would round

`report.to_substrait()` and `report.substrait_contract()` raise `ExportError` for a table condition with an integer bound over 2**53 (`max_rows`, `rows_per`), which the contract's double-typed numbers would have rounded to a different bound ([#4959](https://github.com/AlexanderNenninger/sverify/issues/4959)).

### The check action installs its own release

At a release tag, `distribution/github-action` installs that release of `sverify` and `sverify-dbt` when `version:` is empty, so a workflow pinned to `@v<version>` runs one fixed pair. `version: latest` floats to the newest release, and a number installs that one. On a branch the default is still the latest release. Tags up to `v0.11.0` cannot change: set `version:` there to freeze the pair ([#4960](https://github.com/AlexanderNenninger/sverify/issues/4960); [the action](action-check.md#versions-and-pinning)).

### A report says which version of sverify verified it

A report's JSON keeps the version of sverify that verified the plan in `checker.sverify`,
and writing the report again with a later version keeps it; the top-level `sverify` still
names the version that wrote it. A report written before this change and written again
since says `null` there ([#4961](https://github.com/AlexanderNenninger/sverify/issues/4961)).
`Report.from_json` refuses format 1 with the right history: sverify 0.6 and 0.7 wrote it, and the
fix is to verify the plan again
([#4963](https://github.com/AlexanderNenninger/sverify/issues/4963)).

### A Substrait import refuses what it does not know

`sv.Report.from_substrait` raises an error that names an unknown lens value (`floats` included) or component, where an unknown `floats` read as `plan` and an unknown component raised a bare `TypeError`. It refuses a manifest `format` that is not a whole number of 1 or more, and a Substrait revision other than the ones sverify has written (0.106.0 today), or a plan and manifest that name different ones, with an error that says to upgrade. Every stored fixture still reads ([#4962](https://github.com/AlexanderNenninger/sverify/issues/4962); [stability](stability.md#the-substrait-contract-message)).

An export with a one-column foreign key (`col`, `other`), as sverify before 0.9 wrote it, is refused with an error that says to export the report again, where it raised a bare `TypeError` ([#4994](https://github.com/AlexanderNenninger/sverify/issues/4994)).

### Version checks that a stale checker or plugin could skip

- The checker protocol is 7. A checker of protocol 6 may come from before a
  postcondition that may raise stopped being proved, so sverify refuses it and
  names both protocols
  ([#4990](https://github.com/AlexanderNenninger/sverify/issues/4990)).
- A checker whose `--options` answer gives an engine profile no versions is
  refused: the engine's version could not be checked
  ([#4993](https://github.com/AlexanderNenninger/sverify/issues/4993)).
- `PLUGIN_API` is 19: engine packages need the same release. A verified run
  or refresh on an engine whose version sverify cannot read, from the
  installed package, the session or `Runtime.run_version`, is refused;
  `unverified=True` runs it with a warning
  ([#4992](https://github.com/AlexanderNenninger/sverify/issues/4992)).

### Register a plugin in code

`sverify.profiles.installed(*records)` registers plugin records for a `with`
block, as an installed package's entry points do. The records are checked
and may conflict as a package's are, and `sverify.engines.ENGINES` and
`sverify.sql.DIALECTS` name their engines while the block runs. A notebook
can try a plugin without installing its package (#5000).

### A plugin states the interface revision it is built for

- `ProfilePlugin.built_for` is the plugin interface revision a plugin is built for. Sverify loads a plugin where `PLUGIN_API_OLDEST <= built_for <= PLUGIN_API`, and skips it otherwise, or where it is missing, with a `ProfilePluginWarning` that names the plugin, its revision and the range ([#5001](https://github.com/AlexanderNenninger/sverify/issues/5001)).
- `sverify.profiles.PLUGIN_API_OLDEST` is the oldest revision sverify takes. It goes up only one minor release after a deprecation.
- `PLUGIN_API` is now 19. The engine packages state `built_for=19` and no longer check the revision at import.

### A plugin's names are checked at the engine's first use

- The functions, window functions, refusals, guards, SQL dialect and setting options an engine plugin's record names are checked where the engine is first used. A name sverify doesn't know raises `PluginConflictError`, naming it; before, a misspelt name never matched ([#5002](https://github.com/AlexanderNenninger/sverify/issues/5002)).
- An entry point whose name is not its record's engine warns and is skipped.

### Each engine's own table decides whether it runs a rewrite

Where a verdict rests on doubles within a bound, the checker used to keep the
plan as written on every engine when any built-in engine's table left the
portable profile at an option the rewrite reads. Now each engine asks its own
table ([#5007](https://github.com/AlexanderNenninger/sverify/issues/5007)): an
engine whose table agrees runs the rewrite, and one whose table does not runs
the plan as written, with `"near"` in `report.rewrites.runs`. `Report.to_sql(optimize=True)`
asks the dialect's engine.

An engine sverify has no profile for now always runs the plan as written, also
where the verdict doesn't rest on doubles, and so does
`Report.to_sql(dialect, optimize=True)` for a dialect without a profile; both
took the rewrite before when the built-in engines' tables allowed it.

### A plugin's build fails on a `sorry` of its own

`#check_engine_profiles` now fails when an engine's soundness theorem rests
on a `sorry` other than a generated proof the build left unchecked, or on an
axiom outside sverify's trusted base. A plugin's Lean package that built with an unproved
soundness theorem no longer builds. Build a checker you release with the
generated proofs checked (`check_generated`) (#5008).

### Migration notes come in fragments

A PR that breaks something adds its migration note as one file in `docs/upgrading.d/`, where it used to edit `docs/upgrading.md`; the release folds the files into the section for that release, as it folds the changelog. The notes already in the section stay ([#5096](https://github.com/AlexanderNenninger/sverify/issues/5096)).

### A DuckDB-verified division could run on another engine as exact

([#5114](https://github.com/AlexanderNenninger/sverify/issues/5114))

- A report verified with `semantics="duckdb"` whose plan divides doubles could
  run on Polars or Spark as an exact transfer, though the transfer check read
  nothing about the division. Polars divides by a literal through its
  reciprocal, which can be off in the last bit, so a proved postcondition could
  fail: `x / 3.0` at `x = 2.1` returned 0.7 on Polars and 0.7000000000000001 on
  DuckDB. Releases 0.10.0, 0.10.1 and 0.11.0 do this.
- Such a report is now refused on Polars and Spark, also where the divisor can't
  be zero. To run the plan there, verify it with `semantics="portable"`. Reports
  run on DuckDB are not affected.

### Spark's correlation of tiny values raises instead of returning -1

On Spark, the correlation of finite values whose squared deviations underflow
returned `-1`, whatever the reference's number was. The engine gives NULL
there, and the clamp turned the NULL into `-1`. The written query now raises
"overflow to infinity", as it does where the engine gives NaN for finite values
(#5117).

### Polars no longer flattens a list of lists

In 0.11.0, a verified plan run on Polars could return wrong lengths or drop rows, with no error. A list built from other lists, such as `[a, b]` of two list columns or of two collected lists, held their items instead of the lists. Its length was therefore wrong, and so was any filter on that length. Such a list now holds its lists, as on DuckDB.

Of the releases checked, only 0.11.0 is affected: 0.9.0, 0.10.0 and 0.10.1 refuse these plans on Polars. If you ran such a plan on Polars with 0.11.0, run it again. ([#5126](https://github.com/AlexanderNenninger/sverify/issues/5126))

### Decimal arithmetic on a NULL literal runs

sverify proved `-CAST(NULL AS DECIMAL(10,2))`, and `abs`, `+`, `-` and `*` with such a literal, and then refused to write their SQL. They now run on the SQL engines and give NULL. ([#5127](https://github.com/AlexanderNenninger/sverify/issues/5127))

### An upgrade no longer drops rows that only a sink holds

The first refresh after an upgrade computes stored nodes again. Two kinds of
sinks lost rows by it, without a word. Now the refresh raises a `ValueError`,
the sink keeps its rows, and the message says what to do: write the node to a
new sink and keep the old one as the record, or stay on the earlier version.

- A node over a source with `arrives_within`, on a `DeltaSink` or your own sink
  with `keeps_retired = True` that sverify 0.11 or earlier wrote. Such a sink
  may hold final buckets whose rows the source has deleted. Most of these nodes
  resume instead (#4303)
  ([#5136](https://github.com/AlexanderNenninger/sverify/issues/5136)).
- A node over `from_query`, `from_files` or a source of your own with
  `restore`, where the sink holds a row that the view computed again lacks
  ([#5137](https://github.com/AlexanderNenninger/sverify/issues/5137)). Where
  nothing is missing, the sink is written again as before.

`from_query` reads the cursors that 0.11 recorded, where it read the whole
table again. The reason "the plan changed" says where the query may be the
same and sverify reads it in another way since the release that wrote the
sink.

After a change of a node's own plan, over such a source, the refresh report
says that the sink was rebuilt from what the source returns now, with its rows
before and after.

### `sv.approx` moves a decimal's bound exactly

`sv.approx` moved the bound of a decimal or an integer column in doubles. A double can't hold
every whole number above 2⁵³, so the bound less its tolerance could be rounded past what the
tolerance allows:
`sv.approx(_.h >= 2**53 + 1, abs=0.0)` was proved of a column that holds 2⁵³. The bound on an
integer or a decimal column is now exact, and a tolerance is read as you write it, so
`abs=0.29` is 29/100. A `Decimal` bound, such as
`sv.approx(_.price >= Decimal("1.10"), abs=0.01)`, raised a `TypeError` and is now read
([#5144](https://github.com/AlexanderNenninger/sverify/issues/5144)).

### A `Decimal` bound keeps its value where Ibis runs or writes it

Ibis writes a bare `Decimal` at its backend's default type, `DECIMAL(18, 3)` on DuckDB, which
rounds a bound with more than three decimals. Sverify now gives the number a type that holds
it ([#5146](https://github.com/AlexanderNenninger/sverify/issues/5146)):

- A data check on a memtable or a table of your own Ibis backend read
  `_.h >= Decimal("1.1234")` as `h >= 1.123` and accepted 1.1231.
- `sverify.odcs.export` and the OpenLineage facet published the rounded bound.
- With `on_violation="quarantine"`, a row between the two bounds held the node. It is now set
  aside, and the other rows are stored.
- Two conditions on a parameter that differ past the third decimal had one label.

On an Ibis table, a condition is refused where Ibis takes the number at no exact type: with
`fill_null`, `ifelse`, `greatest`, `%`, `+` or `-` and a number of more decimal places than the
column, or where 38 digits can't hold both. The message says what to write. A plan sverify
writes and runs was not affected.

### Exported conditions state large whole numbers exactly

A `Decimal` bound above about 1.4×10¹⁴ that ends in zeros could be exported with an exponent,
which DuckDB reads as a double: `_.h >= Decimal("158444026813430")` was written so that it
read as 158444026813430.016. This affected the ODCS export, the OpenLineage facet and a
sink's contract record. The number is now written in full where the exponent doesn't read
back as the same value
([#5153](https://github.com/AlexanderNenninger/sverify/issues/5153)).

### A node that stops dropping time buckets keeps the final ones in its sink

After you add a `max_rows` to a node over a source with `arrives_within`, or remove
the `arrives_within`, the node no longer drops its final buckets. The source's next
expiry then deleted the earlier final buckets from the sink, or replaced a row by one
computed from what the source had left. Such a refresh now raises a `ValueError` and
writes nothing ([#5169](https://github.com/AlexanderNenninger/sverify/issues/5169)).

### Upgrading keeps final time buckets after `arrives_within` was removed

A node that once dropped its final time buckets into its sink and no longer has
the `arrives_within` looked like any other to the upgrade, which replaced the sink
with what the source still had. On a sink that sverify 0.11 or earlier wrote, a node
grouped by a time bucket is now compared first: if the sink holds a row the result
lacks, the refresh raises a `ValueError` and writes nothing
([#5176](https://github.com/AlexanderNenninger/sverify/issues/5176)).

### CORR raises where a spread leaves the range the engines' arithmetic holds

A `CORR` whose side has a spread (largest minus smallest value), or whose two
spreads have a product, below about 3e-145 or above about 8e140 raises
"overflow to infinity" in written SQL and on Polars, from the data alone. Before,
Spark and Polars returned a wrong number there under a proved verdict (0.8998
for 1.0 near 1e-81, 0.0 for 1.0 near 1e77) and DuckDB near 1e-162 (-1.0 for
-0.78). A constant side stays NULL
([#5191](https://github.com/AlexanderNenninger/sverify/issues/5191)).

### Decisions on a rounded double are refused in more places

An engine adds doubles in an order of its own, so a `SUM`, an `AVG` or a statistic of doubles
is rounded differently from run to run. Sverify refuses a plan that decides rows on such a
value, and missed these cases:

- An aggregate's own `ORDER BY` and `DISTINCT`: `first(x ORDER BY total)`, `collect` or
  `group_concat` in that order, and `COUNT(DISTINCT total)`, with `total` a sum of doubles.
  DuckDB, Polars and Spark could return a wrong value for a plan reported as proved. These
  plans are now refused: order by, or count, an exact column, such as a sum of decimals or
  integers ([#5200](https://github.com/AlexanderNenninger/sverify/issues/5200)).
- `HAVING SUM(total)` or `AVG(total)`, where `total` is itself a sum of doubles: the check a run
  makes on the data covered the outer sum alone
  ([#5214](https://github.com/AlexanderNenninger/sverify/issues/5214)).
- `MODE(total)`, and a function that jumps: a remainder as in `total % 1.0`, `atan2`, `tan` and
  a black box.
- `reproducible=` with a plan verified under the engine's own semantics
  (`semantics="duckdb"`): a rank, a `LIMIT` or a `GROUP BY` on a sum of doubles was accepted,
  and two runs could give different rows. A sink's default asks for the same and accepted it
  too. The run is now refused. Without `reproducible=` it runs as before
  ([#5201](https://github.com/AlexanderNenninger/sverify/issues/5201)).
- `run(unverified=True, reproducible=...)`: such a plan, or one with a `HAVING` on a sum of
  doubles, is now refused.
- `run_sharded(reproducible=sv.equivalent(floats="plan"))`: a plan with a `HAVING` on a split
  double needs `tolerance=True`, whose result says whether the kept rows are exact
  (`Sharded.rows_exact`).

### A root or logarithm of a rounded double stays inside its domain, or is refused

An engine rounds a sum or mean of doubles in its own way, and `sqrt(0.1 - mean)` is outside the
root's domain where the engine's mean lies just above 0.1. DuckDB returned NaN and Polars NULL,
although `IS NOT NULL` was proved. The same held for `ln`, `log10`, `log`, `asin` and `acos`.
Such a plan is now refused on the engine, unless the engine's own value is sure to stay inside
the domain. The usual forms still run: a root of a sum or mean of squares or of a variance, a
logarithm of a sum or mean of positive values, and a ratio of two sums
([#5204](https://github.com/AlexanderNenninger/sverify/issues/5204)).

An operation on such a double that may overflow on the engine alone is refused too: a mean
times a constant close to the largest double was infinite on DuckDB under a proved verdict.
For a mean without a row cap the check is a precaution, not a proof
([#5230](https://github.com/AlexanderNenninger/sverify/issues/5230)).

### The sign of a difference from a rounded double is no longer taken as proved on the engines

With `x` at most 0.1, `0.1 - AVG(x) >= 0` holds of the exact mean, but DuckDB and Polars round
the mean of three values of 0.1 up and return -1.4e-17. Sverify ran such a plan and reported the
postcondition as proved. It now refuses the route, as it does for `AVG(x) <= 0.1`; use
`sv.approx`, or state a tolerance. A sign that the engines do keep still runs: that of a `SUM`,
`AVG` or variance itself, and through a negation, a factor of known sign, a sum of terms of one
sign, and `COALESCE`, as in `total * 2 >= 0`, whose evidence on an
engine is now `tested`. With `x` at least 0.01, `AVG(x) > 0` now runs without a row cap as well
([#5205](https://github.com/AlexanderNenninger/sverify/issues/5205)).

### A refresh checks a filter on a double sum before it stores rows

A refresh could store a table without a group that belongs in it, although the plan
was proved: a `HAVING` on a `SUM` or `AVG` of doubles, where a group's sum lies so
close to the threshold that the engine's rounding decides. `Report.run` refuses such
data. A refresh now makes the same check on the rows it reads, raises a
`PreconditionError`, also under `on_inferred="warn"`, and leaves the sink as it was
([#5207](https://github.com/AlexanderNenninger/sverify/issues/5207)). A way out is
to write the aggregate to a sink of its own and to filter in the next node. The
check is one more query per refresh of such a node: on 10 million rows it added
20 to 130 % to the time of the node's own query, at most 0.3 s on one laptop.

The check, and the rule that no filter, sort or grouping reads a double the engine
rounds, now judge the whole query of a node. A node of several transforms was judged
step by step, so a later step could filter on a sum of an earlier one unchecked. Such a
node is refused where the engine may keep other rows: write the earlier step to a sink
of its own.

A node that keeps its sums exactly, such as a plain `GROUP BY` with a `HAVING`,
needs no check and was right. Without pandas installed, as after
`pip install "sverify[polars,delta]"`, 0.11 stored the engine's rounded sums for such a
node without a word. It now keeps them exactly there too, and the first refresh computes
the rounded ones again. A node that resumes on final time buckets keeps their stored
rows, and its warning says that their sums may be rounded and a filter on one was not
checked.

### Two jobs that refresh one node no longer leave rows in its sink twice

A job that finds its epoch already stored by another job skips its write. It then
took the stored rows for its own. Where the two had computed a double `SUM` that
differs in its last digits, which a sink allows by default, the job's next refresh
left both rows in the table, or failed with a `DeltaError` until the job was
restarted. The job now goes on from the rows the sink holds
([#5217](https://github.com/AlexanderNenninger/sverify/issues/5217)).

A sink of your own that can't be read back (no `source()`, or not
`writes_atomically`) is replaced once after each restart that finds its epoch stored,
where it got a change. One with `keeps_retired = True` still gets changes only.

### A postcondition that rests on an unproved error bound says `tested`

`Postcondition.robust_on` named DuckDB, Polars and Spark as proved for a postcondition such as
`AVG(CAST(d AS DOUBLE)) <= 101`, with `d` a decimal, though the report marks that column's error
bound as not proved. It names no engine there now. It is also asked engine by engine: a promise
on the sign of a variance or deviation names DuckDB and Polars, and no longer Spark, whose update
no theorem covers. Verdicts and routes are the same
([#5233](https://github.com/AlexanderNenninger/sverify/issues/5233)).

### DuckDB's COVAR_* and CORR and all of Spark's statistics are tested, not proved

The tables say tested, where 0.11.0 said proved, for DuckDB's `COVAR_SAMP`, `COVAR_POP` and `CORR` and for Spark's `VAR_SAMP`, `VAR_POP`, `STDDEV_SAMP`, `STDDEV_POP`, `COVAR_SAMP`, `COVAR_POP` and `CORR`. The proofs were about a step that DuckDB's covariance update (rounded once) and Spark's variance update (`delta * (delta - deltaN)`) do not run, and 0.11.0's Spark rows cited a theorem about DuckDB's functions. No result changes. DuckDB's `VAR_*` and `STDDEV_*` and all of Polars's statistics stay proved. `Report.epsilon`'s `proved_on` no longer lists DuckDB for `COVAR_*` and `CORR`, or Spark for any statistic.

### Splitting a node no longer drops final time buckets from its 0.11 sink

A sink that 0.11 wrote may hold rows that its source no longer has, such as final time
buckets. If you split its node in two and kept the sink for the last step, the first
refresh replaced the sink and lost them. It now raises a `ValueError` and writes nothing
if the sink holds a row that the new result lacks
([#5247](https://github.com/AlexanderNenninger/sverify/issues/5247)). Write the last node
to a new sink, and keep the old one as the record. Or move the old table away and refresh
again, and the node is written to the same place from its sources; delete the old table
only once you have compared the two, as its history goes with it. The same holds where a
source of the node was created again, or is at a lower version than 0.11 recorded: moved
to another folder, or rolled back. It applies to a `DeltaSink`, to a sink of your own
with `keeps_retired = True` that can be read back (`source()` and
`writes_atomically = True`), and to a node over `from_query` on any such sink or an
`IcebergSink`. Data that arrived since 0.11's last refresh can stop such a split too. The
messages that advise to split a node now say this.

### INTEGER arithmetic overflows at its declared width

Sverify computed some INTEGER sums, differences and products at 64 bits, where
DuckDB raises past 2147483647: with `any_value(a)`, `l[1]`, an unnested
element, a column of `greatest(a, 0)`, or a `CASE` that reads no column.
`verify` proved the plan and the run returned the larger number. It now reports
the overflow ([#5257](https://github.com/AlexanderNenninger/sverify/issues/5257)).

### SQL lift: pipe syntax is refused

The SQL lift refuses pipe syntax (`FROM t |> LIMIT 1 |> WHERE x > 1`) in every dialect, in a dbt model and in the SQL of an OpenLineage event too. It read Spark's with the steps in another order, so that query filtered before the limit and a verified plan could return other rows than Spark. Write each step as a CTE instead ([#5276](https://github.com/AlexanderNenninger/sverify/issues/5276)).

### SQL lift: no clause of a nested query is ignored

A `QUALIFY` in a CTE, a derived table, a side of a join, a set operation or an `EXISTS` keeps its filter; the lift dropped it anywhere but in the outermost `SELECT` ([#5335](https://github.com/AlexanderNenninger/sverify/issues/5335)). `TABLE t` keeps an `ORDER BY`, `LIMIT` or `OFFSET` of its own ([#5340](https://github.com/AlexanderNenninger/sverify/issues/5340)), a `VALUES` keeps the columns its alias doesn't name, as `col1`, `col2`, … ([#5331](https://github.com/AlexanderNenninger/sverify/issues/5331)), and `ORDER BY (2)` is the position 2 ([#5336](https://github.com/AlexanderNenninger/sverify/issues/5336)).

The lift refuses what it can't read yet: a join in parentheses that starts with a query and has no alias ([#5350](https://github.com/AlexanderNenninger/sverify/issues/5350)); a clause after a query in parentheses, `(SELECT …) LIMIT 1` ([#5329](https://github.com/AlexanderNenninger/sverify/issues/5329)), also in an OpenLineage event's statement ([#5332](https://github.com/AlexanderNenninger/sverify/issues/5332)); `ORDER BY` a column that `* REPLACE` or `* RENAME` makes ([#5337](https://github.com/AlexanderNenninger/sverify/issues/5337)); `ORDER BY +2`, `+c` and `-(-2)`; and `count(DISTINCT *)`, `count(*, a)` or a `count` of a `*` with `EXCEPT`, `REPLACE` or `RENAME`.

### The check action reads a dbt project's catalog again

The action compiles a dbt project into a directory of its own, and its `sverify-dbt check` then found no `catalog.json` there: seeds had no column types, so every model that reads one was refused and no test was proved. The action now copies the project's `target/catalog.json` next to the compiled manifest. A workflow that ran `dbt docs generate` before the action on 0.11.0.dev builds since 2026-12-20 gets its proved tests back.

## 0.11.0 (2026-12-13)

Engines are packages of their own behind one plugin API, Spark SQL and Polars run more of the reference, and a contract can let some rows fail or check a dataset as a whole. Several changes need a job to act; the breaking entries come first:

- `sv.sql` takes its input tables in `tables=`, a mapping.
- A SQL schema's type names are read as DuckDB reads them: `int8` is BIGINT, `float` is REAL, `int` is 32 bits.
- An unstated engine, dialect or semantics has one meaning: `sv.transform` infers its semantics as `sv.verify` does, so a verdict can change, and a plan runs on the default engine's plugin.
- `route.profile` and `report.meaning.profile` are `.semantics`, and 0.9's renamed names raise Python's own errors.
- The CLI's JSON names errors by the exceptions' codes (`memory_limit`, `precondition_failed`, `route_refused`); the exit codes are unchanged.
- The report's JSON is format 6, and `Report.from_json` reads formats 2 to 6.
- `sverify-dbt check --json` is gone: write `--format json`.
- An engine plugin is built against `PLUGIN_API` 14 (0.10.1 had 5): the entries on the engine boundary say what moved.

The check action is referenced by this release's tag, `AlexanderNenninger/sverify/distribution/github-action@v0.11.0`.

Known issue: on Spark, a query whose `LEFT JOIN` condition guards an operation in a `WHERE` that reads only the joined table can raise at run time although its report lists no issue. Spark runs the join as an inner join and evaluates the `WHERE` on the joined table's rows before the condition, as in `LEFT JOIN b ON a.k = b.k AND b.d <> 0 WHERE 10 div b.d > 1` ([#3993](https://github.com/AlexanderNenninger/sverify/issues/3993)). 0.10.1 has the same gap.

### Fixed: wrong proofs on UNPIVOT's name column (0.8.0 to 0.10.x)

sverify 0.8.0 through 0.10.x could prove a wrong result for a DuckDB `UNPIVOT` whose `IN` list spells a column differently from its declaration, such as `IN (jan, feb)` over columns `Jan, Feb`. DuckDB names each row by the declared column (`'Jan'`), while sverify used the `IN` list's spelling (`'jan'`). So a report could prove a postcondition on the name column that DuckDB's result breaks. Re-verify any such plan proved with those releases.

sverify now names the row as the input declares the column: a table's schema, an alias in a subquery or CTE, or, for a column selected without an alias from one table or CTE, that source's declaration. Where it cannot read the declaration, it refuses an unlabelled column: a `SELECT *`, a column selected over a join, or a CTE name used twice or only out of scope. Label the column with `IN (jan AS 'jan')` ([#4076](https://github.com/AlexanderNenninger/sverify/issues/4076)).

### Breaking changes

### Breaking: `sv.sql` takes its input tables as a mapping

A SQL model's inputs are now one mapping, as `sv.verify` takes them, so a table
can be named `name`, `dialect`, `semantics` or `tables`. The keyword spelling
is removed with no alias and raises `TypeError`; a step inside `pipe`
is unchanged
([#3117](https://github.com/AlexanderNenninger/sverify/issues/3117)).

### Breaking: a SQL schema's type names are DuckDB's

- `verify(sql, tables=...)` reads type names as DuckDB names them, because the query is DuckDB's SQL. This is a breaking change for SQL schemas:
  - `int8` (or `INT8`) is now BIGINT, not an 8-bit integer; write `TINYINT` for 8 bits;
  - `float` (or `FLOAT`) is now the 4-byte REAL, not float64; write `DOUBLE` or `float64` for 64 bits;
  - `int` is now INTEGER, 32 bits, not int64; write `BIGINT` for 64 bits;
  - `decimal` is now `DECIMAL(18,3)`, DuckDB's default, not an unparameterized decimal; write the precision and scale;
  - `interval` is now an interval in microseconds, not seconds.

  A `NOT NULL` suffix or Ibis's `!` prefix still works, and a name DuckDB does not know is still read as Ibis's (`float64`, `!string`). Before, Ibis's reading came first, so a proof could miss an overflow DuckDB raises.
- The `tables` of an Ibis expression keep Ibis's names, unchanged.
- sverify-dbt passes DuckDB's `DESCRIBE` types, so its `FLOAT` columns are now REAL, as DuckDB stores them (#3144).

### Breaking: one meaning for an unstated engine, dialect and semantics

- `sv.transform` takes `sv.verify`'s default semantics. Unstated, the semantics
  is the one every `sv.sql` step of the body names, else `"portable"`. A body
  whose SQL is all `sv.sql(..., semantics="duckdb")` is now verified under
  DuckDB's semantics, as `sv.verify` of the same expression already was, so its
  verdict can change.
- The engine that runs a plan where none is named is the one whose plugin says
  it is the default, or else the only engine installed. With several engines
  and no single default, running a plan without naming an engine raises
  `ValueError` and names them, where before it took whichever was found first.
- `Report.to_sql()`, `Node.to_sql()`, `Report.route()` and
  `sverify.testing.assert_contract()` default to that engine, as `Report.run`,
  `Node.refresh` and `sv.connect` do. Where DuckDB is installed this gives the
  same result as before.

The dialect `sv.sql` reads stays `"duckdb"`: the meaning of a query never
depends on what is installed
([upgrading](upgrading.md#after-010),
[#3390](https://github.com/AlexanderNenninger/sverify/issues/3390)).

### Breaking: 0.9's renamed names raise Python's own errors

0.10 kept 0.9.0's hints for one release, and they are now gone. A public name
0.9.0 renamed (`sverify.types.Observation`) and the removed flags `--json` and
`--output-format` now raise Python's own `AttributeError` or argument error,
without naming the replacement. [Upgrading](upgrading.md#from-08-to-09) lists
each replacement ([#3390](https://github.com/AlexanderNenninger/sverify/issues/3390)).

### Breaking: `Route.semantics` and `Meaning.semantics`

`sverify.types.Route.profile` and `sverify.types.Meaning.profile` are now
`semantics`, the one name of the public API for the profile a proof is under,
as in `verify(semantics=)`, `Report.semantics` and the report's JSON, whose
route key was already `semantics`. The old attributes raise `AttributeError`
([upgrading](upgrading.md#after-010),
[#3390](https://github.com/AlexanderNenninger/sverify/issues/3390)).

### Breaking: the CLI's error codes are the exceptions' codes

The `code` of an error in `sverify check --json` and the other commands' JSON is now the exception's own `code` from `sverify.errors` ([#3620](https://github.com/AlexanderNenninger/sverify/issues/3620)). `memory` becomes `memory_limit`. A failed precondition prints `precondition_failed` instead of `not_proved`, and a refused route prints `route_refused` instead of `error`. `sverify explain` explains every code the CLI prints. Exit codes are unchanged.

### Breaking: the report's JSON is format 6, with `rewrites` as `report.rewrites` gives it

`report.rewrites.rules` lists the rules of the rewrite the checker gives a
run, in the order they fired, and is empty where `gate` keeps the plan as
written. Before, it listed every rule the checker's analysis applied with all
rules on, including rules a run never takes. The report's JSON is format 6:
`rewrites` is an object with those rules by id (`distinct_key`), the gate and
each run's reason, and the top-level `run_gate` is gone. `Report.from_json` reads formats
2 to 5 as before ([Upgrading](upgrading.md#after-010)). `Rewrites.gate` and
`Rewrites.runs` are typed by `sverify.report.RewriteGate` and
`RewriteRunReason`. `run`'s and `to_sql`'s `optimize` is the final name, and
both docstrings state the rule behind their defaults: a rewrite is taken by
default exactly where its preconditions are checked on the data
([#3837](https://github.com/AlexanderNenninger/sverify/issues/3837)).

### Breaking: sverify-dbt writes its formats with sverify's own, and `--json` is gone

`sverify check` gains `--format junit`: a suite per file, a case per node or transform. `sverify.cli` exports `github`, `sarif`, `junit` and `budget`, the writers and the time budget `sverify check` uses, and `sverify-dbt` takes them instead of its own copies, importing no underscore name of sverify. `sverify-dbt check --json` is removed, as `sverify check --json` was in 0.9: write `--format json`. The SARIF log of `sverify-dbt check` gains the model's name under each result's `properties.nodes` ([#3387](https://github.com/AlexanderNenninger/sverify/issues/3387)). A refusal in `sverify-dbt check` names the construct sverify reports (`UnsupportedError.construct`) instead of a phrase cut from the message, and a need on `IS NOT NULL` is suggested as `not_null`.

### Other changes

The entries below follow in the order of their issues.

### `ibis.now()` under Polars says why it stays refused

Under `semantics="polars"`, or on tables bound to Ibis's Polars backend,
`ibis.now()` and `ibis.today()` stay refused, and the message now names the
reason: Ibis's Polars backend gives each call in a query a value of its own,
where the context source holds one
([polars-current-timestamp-per-query](../engines/polars/facts/polars-current-timestamp-per-query.json),
[#1098](https://github.com/AlexanderNenninger/sverify/issues/1098)).
Polars's own SQL gives one value per query.

### `CURRENT_TIMESTAMP` and `CURRENT_DATE` verify as inputs

Sverify reads `CURRENT_TIMESTAMP` and `now()`, `CURRENT_DATE` and `today()` in
DuckDB's SQL, and `ibis.now()` and `ibis.today()` under DuckDB's or the portable
semantics on DuckDB or unbound tables, as the columns `now` and
`today` of a one-row input, `sverify_context`
([the context source](decisions.md#d80-environment-values-are-inputs-the-context-source)).
Every proof holds for every value of them, and a key or a row count of the plan
keeps its proof through them. `Report.run` binds them once per run and the
report's notes show the binding. An incremental view in SQL that reads them is
recomputed on every refresh, and says why
([#742](https://github.com/AlexanderNenninger/sverify/issues/742)).
DuckDB gives them one value per statement, the transaction's start
([duckdb-current-timestamp-per-statement](../engines/duckdb/facts/duckdb-current-timestamp-per-statement.json)).
A contract cannot name the context yet, `to_sql` does not write it yet, and
other dialects, a precision (`CURRENT_TIMESTAMP(3)`), `random()` and `uuid()`
stay refused ([#1098](https://github.com/AlexanderNenninger/sverify/issues/1098)).

### `CURRENT_TIMESTAMP` and `CURRENT_DATE` under Spark

Spark gives `current_timestamp()`, `now()` and `current_date()` one value per
query, fixed by its optimizer
([spark-current-timestamp-per-query](../engines/spark/facts/spark-current-timestamp-per-query.json)).
So `ibis.now()` and `ibis.today()` read the context under `semantics="spark"`
and on PySpark tables, as under DuckDB's: Ibis's PySpark backend writes them
as `CURRENT_TIMESTAMP()` and `CURRENT_DATE`. Spark's SQL lift reads these
functions from the context as well, and refuses them only for their types: it
reads no dates or timestamps yet
([#866](https://github.com/AlexanderNenninger/sverify/issues/866)).

An engine's plugin names the fact this rests on, `ProfilePlugin.context_fact`.
`PLUGIN_API` is 6: engine packages need the same release.

### Docs: adding a SQL dialect from outside

[Add a SQL dialect from outside](build-an-engine-plugin.md#reading-the-dialect) shows how a package of your own teaches sverify to read another dialect's SQL: the `SQLFrontEnd` of a `ProfilePlugin`, its lift, what sverify and the lift each guarantee, writing plans back as SQL, and the tests a front-end needs, through a toy dialect whose examples run ([#1362](https://github.com/AlexanderNenninger/sverify/issues/1362)).

### sverify-dbt counts the tests of a refused model

`sverify-dbt check` lists the tests of a model it refuses before reading them as not checked: a Python model, a model with no compiled SQL, one whose input it cannot read, and one DuckDB cannot plan. Before, those tests were missing from the result and its summary, so a project's test count came out low ([#1487](https://github.com/AlexanderNenninger/sverify/issues/1487)).

### sverify-dbt points a refused clock function to run_started_at

A model using a clock function that sverify refuses, since its value differs on every run, now gets a refusal that suggests dbt's `'{{ run_started_at }}'::timestamptz` (in UTC), `'{{ run_started_at.date() }}'::date` or a `{{ var() }}`, which dbt compiles to a constant that sverify reads. `random()` and `uuid()` keep sverify's own hint.

### Counts of intervals and `epoch_ms` in DuckDB's SQL

- `n * INTERVAL 1 DAY` and `INTERVAL (n) DAY` with an integer column `n`
  (dbt's `dateadd` on DuckDB), added to a DATE or a TIMESTAMP. A count of
  months still needs a constant.
- `epoch_ms(n)`, the TIMESTAMP `n` milliseconds after 1970-01-01.
- A DATE plus an interval computed from timestamps (`day + (ts - ts)`), a
  TIMESTAMP as in DuckDB.

### More of DuckDB's SQL lifts

- `FROM t, UNNEST(l) AS u(x)` and `CROSS JOIN UNNEST(…)`: an UNNEST joined
  laterally, as the select-list UNNEST reads it.
- `||` with an integer or boolean operand, which DuckDB casts to VARCHAR.
- `CAST(x AS BOOLEAN)` of an integer: `x <> 0`.
- `string_agg(DISTINCT …)` and `LISTAGG(DISTINCT …)` without an ORDER BY.
  sverify proves plans with them; writing them back to SQL is not supported
  yet ([#177](https://github.com/AlexanderNenninger/sverify/issues/177)).

### Fixed

- `ORDER BY i` below `SELECT i::VARCHAR` (or another cast or expression of
  `i` without an alias) sorts by the column `i`, as DuckDB does, not by the
  cast's value.

### The SQL lift reads a lateral UNNEST with a bare alias

`FROM t, UNNEST(l) AS u` is now read as DuckDB reads it: the column is named `u`, and `u` in the query is that column ([#177](https://github.com/AlexanderNenninger/sverify/issues/177)). It was refused.

### A how-to page for proved rewrites

[Proved rewrites](how-to-rewrites.md) shows how to read `report.rewrites`
(the rules applied, the checker's `gate` and each run's reason in `runs`),
how to run the plan as written with `run(optimize=False)`, how to write the
rewrite with `to_sql(optimize=True)`, and which routes take the rewrite by
default ([#1787](https://github.com/AlexanderNenninger/sverify/issues/1787)).

### `Report.rewrites` says what the checker rewrote

`report.rewrites` gives the rules the checker applied to the plan with the
facts of `requires`, by id such as `distinct_key`, the gate that kept the plan
as written where it gave no rewrite to run, and per engine why its last run took
the plan as written. The report's JSON keeps its `rewrites` and `run_gate`
fields. `to_sql`'s `optimize` is a final name
([#1787](https://github.com/AlexanderNenninger/sverify/issues/1787)).

### Long `IN` lists check in time linear in their length

The checker's time for `x IN (...)` grew with the square of the list's length
past a few hundred values: the analysis, the parse of the written plan and
several walks over a condition each went down the `OR` chain again at every
level. One check of 1,000 values now takes about 0.2 s on homelab, down from
5.6–7.7 s, and one of 10,000 about 1 s, down from about 25 minutes. The
verdicts are the same
([#1902](https://github.com/AlexanderNenninger/sverify/issues/1902)).

From 3,000 values `verify` raised `RecursionError`: the checker wrote the list
back as a chain of `OR`s nested a level per value, deeper than Python decodes.
It now writes the list as one `or` of its equalities, which stays flat however
long the list is ([#3370](https://github.com/AlexanderNenninger/sverify/issues/3370)).

### The output's data size, proved

Where the output has a row bound and every column a bounded width, the report's
"known about the output" gives its data size beside the rows:
`rows: at most 1,000,000 × 16 B = 16.0 MB of data`. A cell counts its kind's slot
(8 bytes for a BIGINT, 16 for a decimal or a string) plus a string's bytes, so a
string column has a width when its values come from a known list. Lean proves the
bound on every row order the reference allows (`Rel.bytes_le_capped_all`,
[proofs](proofs.md)). It bounds the data, not the engine's memory
([#219](https://github.com/AlexanderNenninger/sverify/issues/219)).

### Proposals recorded on the report

`sverify.proposers.propose_rewrite` now records each proposal it returns on the
report, in `Report.rewrites.proposals`, with the checker's verdict
([#2245](https://github.com/AlexanderNenninger/sverify/issues/2245)). The
report's JSON writes them under `rewrites.proposals` where there are any. The
record changes no plan a run takes, and it is outside the 1.x promise, as
`sverify.proposers` is ([stability](stability.md)).

### Rewrite proposers, confirmed by replay

An optimizer can now plug in as a proposer of the kind `"rewrite"`
(`sverify.proposers`, [#2245](https://github.com/AlexanderNenninger/sverify/issues/2245)).
It gets the transformation, the checker's rules, the request's keys and the
caller's statistics, and proposes a script of rules, each at a position in
the plan.
`sverify.proposers.propose_rewrite` runs one by name, and the checker
(`substrait-check --confirm`) replays the script and confirms it, or refuses
it with a reason. A confirmed rewrite refines the plan up to the order of rows
(`Rel.replay_sound`), and no plan sverify runs changes yet. The interface is
outside the 1.x promise ([stability](stability.md)).
`sverify.proposers.Verdict` is now `sverify.proposers.Confirmation`, so that it
is not confused with the report's `sverify.Verdict`.

### sverify-dbt checks dbt-spark projects

`sverify-dbt check` reads a project on any adapter whose SQL an installed sverify profile reads, matched by the manifest's `adapter_type`, and refuses any other with the list of those it reads. Spark (`spark`, dbt-spark) is the first beside DuckDB: its models are read by the Spark lift and verified under Spark's profile, and their column types come from the lift. A test's own SQL on Spark is checked within a small subset that reads alike in DuckDB's SQL ([sverify-dbt's README, Adapters](dbt-reference.md#adapters)). `databricks` is refused. A profile plugin from outside adds an adapter by registering a SQL front-end named after it ([#2450](https://github.com/AlexanderNenninger/sverify/issues/2450), [#866](https://github.com/AlexanderNenninger/sverify/issues/866)).

In `--format json`, each model's column types of its compiled SQL are `types`, in its engine's names, where they were `duckdb_types`.

### Polars runs covariance and correlation

Polars runs `cov` and `corr` (SQL `covar_samp`, `covar_pop`, `corr`) of two
doubles, grouped or not, with its own `pl.cov` and `pl.corr`
([polars-cov](../engines/polars/facts/polars-cov.json),
[polars-corr-2](../engines/polars/facts/polars-corr-2.json)), within the bound
sverify proves for it and with the reference's NULL cases. A correlation of one
pair or of a side whose values are all equal is NULL, grouped and ungrouped: the
writer decides it from counts, `min` and `max`, where Polars's own value is NaN, 0
or a residue that depends on its threads
([polars-corr-degenerate-ungrouped](../engines/polars/facts/polars-corr-degenerate-ungrouped.json));
a side with an infinity raises, as on DuckDB and Spark. Before, the route
refused both on Polars as DuckDB and Spark only
([#2540](https://github.com/AlexanderNenninger/sverify/issues/2540)).

### Polars and Spark run a quantile of several fractions

`quantile([q1, q2, …])` runs on Polars and Spark, grouped or not, with an empty group
giving NULL. Each writer reads the list the plan builds from the quantiles (a chain of
`list_prepend` ending in `[]`) and writes the engine's own list constructor
(`pl.concat_list`, `array`), which keeps NULL elements, their order and their type
([polars-list-constructor](../engines/polars/facts/polars-list-constructor.json),
[spark-list-constructor](../engines/spark/facts/spark-list-constructor.json)). A
`list_prepend` of any other shape stays refused there.

A cast of a string column, `CAST` and `TRY_CAST` alike, is refused on Polars and Spark by
design: it is DuckDB's parsing rules ([#806](https://github.com/AlexanderNenninger/sverify/issues/806)),
which neither engine shares. The refusal names the cast and says it runs on DuckDB; a
cast of a constant string is folded and runs everywhere.

### Engine refusals point at their reason

Refusals no longer point at the closed
[#2540](https://github.com/AlexanderNenninger/sverify/issues/2540). Polars's
`md5` and `sha256` link the fact that Polars has no digests
([polars-string-functions-missing](../engines/polars/facts/polars-string-functions-missing.json)),
the date guards of Polars and Spark name
[#2849](https://github.com/AlexanderNenninger/sverify/issues/2849), and what a
writer does not run yet points to the
[open coverage issues](https://github.com/AlexanderNenninger/sverify/issues?q=is%3Aopen+label%3Acoverage).

### DuckDB's profile states its decimal rounding

Under `semantics="duckdb"`, a decimal's result and a cast to a smaller scale or
from a double round half away from zero, as
[duckdb-decimal-arith](../engines/duckdb/facts/duckdb-decimal-arith.json) finds
DuckDB does. The profile left that rounding open before, so a plan with decimal
arithmetic, TPC-H's among them, was not proved under DuckDB's own semantics. The
profile also states three more choices its facts pin at the reference's:
`substring`'s range
([duckdb-substring-range](../engines/duckdb/facts/duckdb-substring-range.json)),
`variance`'s distribution
([duckdb-var-distribution](../engines/duckdb/facts/duckdb-var-distribution.json))
and `ntile`'s buckets ([duckdb-ntile](../engines/duckdb/facts/duckdb-ntile.json))
([#2545](https://github.com/AlexanderNenninger/sverify/issues/2545)).

### The docs site has a page per release

The docs site keeps the docs of each minor release, built from that release,
and of `main` as "dev". The latest release stays at the site's root, and the
selector in the navbar opens the same page in another version where it has
one ([#2605](https://github.com/AlexanderNenninger/sverify/issues/2605)).

### Refusals name comparisons and acronyms as written

A refusal of the SQL lift names `>`, `>=`, `<`, `<=`, `=` and `<>` as `GT`, `GTE`, `LT`, `LTE`, `EQ` and `NEQ`, and `JSON`, `CTE` and `XML` as one word, where it spelt them out letter by letter (`G T E`). The refused constructs and their messages are otherwise the same ([#2615](https://github.com/AlexanderNenninger/sverify/issues/2615)).

### A rerun needs a statement at every option

The rerun check (`reproducible=`, and a sink's default) now refuses a plan on an engine whose entry says nothing about what two runs give at an option the plan reads (`rerun_unknown`), and on an engine sverify has no profile of. Before, such an option was met on a test. The built-in engines state every option the catalogue reads, and a test keeps it so. An engine package of its own adds its statements to its entry ([#2628](https://github.com/AlexanderNenninger/sverify/issues/2628)).

### The pipelines template checks with the sverify action

The template's `check` workflow runs the sverify action, which puts the findings on a pull request's lines through code scanning, and `scripts/lake.py check` keeps the comment and the Substrait plans; where the findings do not go to code scanning (a private repository, a fork), it marks them as annotations, as before ([template](templates/pipelines/README.md), [#2776](https://github.com/AlexanderNenninger/sverify/issues/2776)).

### A plan that calls `QUANTILE_DISC` or `MODE` says its verdict rests on the writer

The Polars and Spark writers compose `QUANTILE_DISC` (both) and Polars's `MODE` from
a sort and a rank, outside every proof. A report on a plan that calls one now says so
in the engine's `shims`, and the plan's evidence on that engine is `tested`
([the trusted base](trusted-base.md),
[#2824](https://github.com/AlexanderNenninger/sverify/issues/2824)). No verdict changes.

### Continuous quantiles on Polars and Spark are reported as tested

`median()` and `quantile(q)` on Polars and Spark take the two neighbouring
values in sverify's translation, which no proof covers. The report now says so:
the `quantile_guard` rows count as tested, not proved, and
[the trusted base](trusted-base.md) states what is trusted
([#2824](https://github.com/AlexanderNenninger/sverify/issues/2824)). No
verdict changes.

### Spark's ordered `first`, `last` and `array_agg` name the writer's sort

Spark's SQL for an ordered `first`, `last` or `array_agg` sorts the collected
rows itself, and no proof covers that sort. The report now lists it as the
`writer_sort` shim, so a plan with one of these aggregates is class `shim` on
Spark, not `exact`
([#2824](https://github.com/AlexanderNenninger/sverify/issues/2824),
[trusted base](trusted-base.md#trusted)). The label covers every `first`, `last`
and `array_agg` on Spark, ordered or not. Verdicts and results are unchanged.

### Faster checks of plans that read one table many times

The checker keeps one entry per table in a request and works out what it knows of
each table once, where it did so again at every read of the table. A `describe()`
of a wide table reads it once per column, so its check gains the most
([#2873](https://github.com/AlexanderNenninger/sverify/issues/2873)).

### A window measure's NULL skip is written into the plan

The checker now writes a window `first` or `last` that skips NULLs with the window function's
own `null_handling: IGNORE_NULLS` option, and reads it back. DuckDB's writer adds `IGNORE NULLS`
only where the plan states it, where before it added it to every window `first` and `last`
([#2902](https://github.com/AlexanderNenninger/sverify/issues/2902)). The written SQL of
a verified plan is unchanged, and DuckDB's `agg.first` row is proved again.

### One SQLGlot range for users and development

sverify requires `sqlglot>=30.8.0,<30.36`, where it required `<30.18`, and its development
environment resolves inside that range, so users and the tests run the same SQLGlot
([#2955](https://github.com/AlexanderNenninger/sverify/issues/2955)). The floor is
the version SQLMesh pins.

Ibis 12.0.0's DuckDB `create_table` fails with SQLGlot 30.18 and later, a DuckDB syntax
error at `DROP VIEW IF EXISTS` ([SG-7](upstream/bugs/SG-7.json)). sverify doesn't call it.
Code that does pins `sqlglot<30.18` until the Ibis release after 12.0.0.

### The checker names each plan's branch of D77

`substrait-check --contract` reports `d77_branch` when the request asks for it
(`"d77_branch": true`): per engine, whether a plan takes D77's
branch (i), the run over the engine's approximate table, or branch (ii), the earlier
statement over its model, with the reasons a plan stays on (ii)
([D77](decisions.md#d77-what-an-engine-runs-and-what-its-soundness-states),
[#2987](https://github.com/AlexanderNenninger/sverify/issues/2987)). Spark's plans take
branch (ii) until #2824's S6.

### Shimmed first, last and lists compute each value once

Where an engine keeps a NULL that sverify's reference skips (`first`, `last`, `array_agg`), the plan sverify writes for it computed the aggregate twice: once natively and once without its NULLs, and read only the second. It now computes only the second, so the written SQL and the engine's plan carry one aggregate fewer for each of these measures, with the same results ([#2998](https://github.com/AlexanderNenninger/sverify/issues/2998)).

### A route that runs without per-row checks names the column ranges it takes as given

When a verified plan runs on an engine without its per-row checks, the run's route now says so in its `warnings`, and `Report.details()` shows the note under the route. The note names the column ranges in `requires` that the run takes as given, and the run checks them on the data first ([#3011](https://github.com/AlexanderNenninger/sverify/issues/3011)).

### T-SQL lift: integer `/`

`sv.sql(..., dialect="tsql")` from the unpublished `sverify-fabric` package
(#3016) reads `/` of `int` and `bigint`. It truncates toward zero and raises
by zero and at `MIN / -1`, as the Fabric Warehouse does
(`fabric-int-divide`). `/` of any other type is refused, naming #3016.

### T-SQL for the Fabric Warehouse, first slice

`sverify-fabric` adds the `tsql` dialect to `sverify.sql` and the CLI
([#3016](https://github.com/AlexanderNenninger/sverify/issues/3016)).
It reads single-table `SELECT … WHERE` queries with integer `+`, `-`, `*`
and `%`, Kleene logic, integer comparisons and string `=`, each from a fact in
[`engines/fabric/facts/`](../engines/fabric/facts/), and refuses everything
else, naming #3016. Plans read from T-SQL are verified under the reference.

### T-SQL lift: joins, `MIN`, `MAX`, `COALESCE` and scalar subqueries

`sv.sql(..., dialect="tsql")` from the unpublished `sverify-fabric` package
(#3016) reads `[INNER] JOIN` and `LEFT [OUTER] JOIN` with an `ON`, `MIN` and
`MAX` of integers, `COALESCE` of integers and scalar subqueries, each resting
on a Fabric fact. `RIGHT`, `FULL` and `CROSS` joins, `APPLY`, comma joins,
`USING` and `ISNULL` are refused, naming #3016.

### T-SQL lift: the incremental `IF object_id(…)` preamble

`sv.sql(..., dialect="tsql")` from the unpublished `sverify-fabric` package
(#3016) reads an item that opens with `DECLARE @v`, then
`IF object_id(N'S.T') IS NOT NULL BEGIN SET @v = (…) END`, as its `SET` over
`S.T`, where the `SET`'s value over an empty `S.T` is the declared one. A
verdict then holds whether `S.T` exists or not (ruling 396).

### T-SQL lift: `CASE`, CTEs and `UNION ALL`

`sv.sql(..., dialect="tsql")` from the unpublished `sverify-fabric` package
(#3016) reads searched and simple `CASE`, CTEs that don't read themselves and
`UNION ALL`, each resting on a Fabric fact. A simple `CASE` on strings
compares them padded, as `=` does. `UNION`, `EXCEPT`, `INTERSECT`, recursive
CTEs and `CONCAT` are refused, naming #3016; `CONCAT`'s refusal names the
8,000-byte cut the Warehouse makes where no argument is a `varchar(max)`.

### Polars windows: `MIN` of doubles and variances over edge frames

A window `MIN` of doubles on Polars goes through a named shim, `min_ignore_nan`, with its proof, and the window `VAR` and `STDDEV` are tested on one-value, NaN, NULL-only and empty frames against DuckDB. Results don't change ([#2824](https://github.com/AlexanderNenninger/sverify/issues/2824)).

### A `semantics="duckdb"` verdict is DuckDB's own

- Under `semantics="duckdb"` the verdict, each postcondition and each key now
  come from the checker's verdict under DuckDB's own profile, which the run on
  DuckDB follows: it runs natively. Before, they came from the reference's
  proof, so a plan could be proved while DuckDB's run broke a postcondition:
  `AVG` of three 0.1s is 0.10000000000000002, above a proved `a <= 0.1`
  ([#3086](https://github.com/AlexanderNenninger/sverify/issues/3086)).
- A postcondition that holds under the portable semantics and not under
  DuckDB's profile is unproved, with the reason `profile_open`, which names
  the options DuckDB leaves open. The report shows the portable verdict beside
  DuckDB's.
- Some verdicts that were proved are now unproved. Under `semantics="duckdb"`,
  22 of the catalogue's 54 proved plans are unproved, 13 of them TPC-H plans
  through `decimal_rescale`. 2 of the 25 proved tests of sverify-dbt's sample
  project are unproved, and dbt now runs them. One is the `primary_key`
  constraint of `customer_revenue_by_category`, so `sverify-dbt check` on the
  sample project exits 1 under its default `--fail-on contract`. Each of these holds on DuckDB
  too, but the checker does not prove it yet: it judges DuckDB's profile per
  plan, not per postcondition.
- sverify-dbt reads the same verdict, so a test it calls proved is one DuckDB's
  own run satisfies.

### A raise DuckDB adds is an error under `semantics="duckdb"`

- Under `semantics="duckdb"`, a plan that reads an option where DuckDB may
  raise and the reference does not gets an error of kind `own_raise`, which
  names the option: `MIN % -1`, a shift out of range, a degenerate variance,
  a month interval on a time. The verdict is unproved until the plan rules
  it out. Before, PROVED rested on the reference's errors alone, which do
  not list these
  ([#3086](https://github.com/AlexanderNenninger/sverify/issues/3086)).
- A query lifted from DuckDB's SQL already carries `MIN % -1` as a guard,
  which a bound or a literal divisor discharges, so it gets no `own_raise`
  there.

### Conditions written with typed literals are told apart

- Two Ibis deferreds that differ only in a literal's type, such as
  `_.x > 2**53` and `_.x > 2.0**53`, are now two conditions: on an integer
  column they hold on different rows. A proof of one is no longer reused for
  the other.
- An incremental pipeline refuses two different conditions with one label in
  one set of requires, as `sv.verify` and `sv.transform` do.

### Preconditions written as functions are checked one by one

- A precondition written as a function shares its label with every other
  function of the same name: each lambda is `<lambda>`, and the closures of one
  factory share theirs. Where one of them held, from a table's metadata, from
  an earlier proof, from a view of the same pipeline or from an upstream
  transform's guarantee, the others were taken to hold too, and the data was
  never checked against them. A transform could then be proved on data that
  broke its preconditions. sverify now matches conditions by what they state:
  SQL by its text, an Ibis deferred or expression by its structure, and a
  function by its identity
  ([#3087](https://github.com/AlexanderNenninger/sverify/issues/3087)).
- `sv.verify` and `sv.transform` refuse two different conditions with one
  label on one input, or in `ensures`, since a report could not tell them
  apart. Give each function a name of its own, or write the condition as an
  Ibis deferred or SQL.

### PROVED fails closed on open measures and on a missing engines section

- In a plan with an open measure, a continuous quantile, a median or an
  aggregate black box such as `entropy`, PROVED covers every result the
  reference allows, whichever value the measure gives. A postcondition or key
  the checker doesn't prove for all of them is unproved, with the reason
  `open_measure`, which names the measure. `sverify explain open_measure`
  says how to check it on the data.
- An observation of exact doubles (`sv.equivalent(floats="exact")`) is met
  only on an engine the checker judged. A missing or empty engines section in
  the checker's answer no longer lets PROVED through.

### The docs say what a proved engine run covers

- [What a result rests on](trusted-base.md#what-a-proved-engine-run-covers) says what a proved run on an engine covers: the lowering of each expression, on a model of the engine's functions. The writer that prints the lowered plan, with its joins, windows, row numbering and inputs read more than once, is tested on every route. `route.evidence`, the `exact` class, the theorem cards and the docstrings of `Report.run` link to it ([#3100](https://github.com/AlexanderNenninger/sverify/issues/3100)).
- Other corrected statements:
  - The default observation and a sink's default `reproducible=` treat list elements as a multiset and count `-0.0` and `0.0` as one zero and every NaN as one (`PLAN_BOUND`).
  - `sverify check` exits 0 for postconditions that are only checked on the data, unless you pass `--require-proved`.
  - `sverify-dbt` no longer says DuckDB raises on a `SUM` overflow: DuckDB returns a `HUGEINT` and doesn't raise.
  - `route="reference"` raises `ValueError`.
  - Neither `Report.run` nor `Report.to_sql` takes `deterministic=`.

### SQL output columns keep their case

`sv.sql` names each output column as DuckDB does: with the case of its definition, a table's column or an alias as written. Before, the lift lowercased every name, so `SELECT "RegionID" …` gave a column `regionid`, and a contract naming `RegionID` failed with `unique() names unknown columns` ([#3116](https://github.com/AlexanderNenninger/sverify/issues/3116)). Names still resolve without case. Code that read the lowercased names of a mixed-case query needs the names DuckDB gives.

### A correlated scalar subquery of an aggregate lifts

The SQL lift reads a correlated scalar subquery of `count`, `sum`, `avg`, `min` and
`max`, correlated by equalities with the outer query's columns, as TPC-H q2, q17 and q20
write it: `l_quantity < (SELECT 0.2 * avg(l_quantity) FROM lineitem WHERE l_partkey =
p_partkey)`. It becomes a left join with the aggregates grouped by the keys, which keeps
each outer row once and reads `count` as 0 where no row matches, as the subquery does
([#3119](https://github.com/AlexanderNenninger/sverify/issues/3119)). Other shapes
are refused with what they hold: a subquery with GROUP BY or LIMIT, a non-equality on the
outer query, or float keys, whose grouping and `=` can disagree.

### Spark SQL reads more of doubles

- Spark SQL lifts arithmetic of doubles, `CAST(DOUBLE AS BIGINT)` and `sum` and `avg` of doubles under `semantics="portable"` too, through a table proved under the reference that gives Spark's value wherever it gives one (#3120).
- Spark SQL reads doubles in comparisons (`=`, `<>`, `<=>`, `<`, `<=`, `>`, `>=`), `min`, `max`, `count(DISTINCT)`, `ORDER BY` and as keys of `GROUP BY`, `DISTINCT`, `UNION`, `INTERSECT`, `EXCEPT` and joins, under `semantics="spark"` and `"portable"`. NaN equals NaN and sorts above every other double, and `-0.0` equals `0.0`, as in Spark (#3257).
- Spark SQL reads `CASE`, `IF` and `COALESCE` with double arms, `-x` and `IS [NOT] NULL` of a double, under `semantics="spark"` and `"portable"`. `COALESCE` evaluates an argument only where the ones before it are NULL, as Spark does, so an argument that would raise on rows it never reaches raises nothing (#3258).
- Spark SQL reads ``ORDER BY `1` `` beside `SELECT 1` again: a sort key's name binds to an integer literal's column, which Spark names by its digits (#3289).

### Table metadata that contradicts itself proves nothing

A Delta or Iceberg source whose schema or constraints make a column NOT NULL
while its files count a NULL in it now discharges no precondition from its
metadata: each one is checked on the data, and the report says why
([#3121](https://github.com/AlexanderNenninger/sverify/issues/3121),
ruling 380). `refresh(audit=True)` also checks on the data every precondition
the metadata proved, and fails with `AuditError` naming the precondition and
its source. A refresh report marks a precondition proved from metadata
`trusted`, as in `amount_cents >= 0 (Delta constraint, trusted)`, and
[the trusted base](trusted-base.md#the-trusted-parts-in-detail) states what
sverify trusts of a table's writers.

### An unreadable CHECK constraint no longer hides the others

A Delta CHECK constraint sverify can't read, such as a regular expression,
used to keep every other constraint and statistic of its table from proving a
precondition. It now proves nothing on its own, the rest prove what they can,
and a precondition checked on the data names it (`checked on data; unread:
…`). Each such constraint is read once per table schema (ruling 380, T5).

### A Delta sink checks its rows against the constraints it writes

`DeltaSink` checks the rows it inserts against the table's CHECK constraints
and NOT NULL columns before it commits, so a proof that rests on a source
whose files break their own constraints no longer commits rows that break
the sink's ([#3122](https://github.com/AlexanderNenninger/sverify/issues/3122)).
Such rows raise `PostconditionError`, and nothing is committed. A constraint
that delta-rs 1.6 would store as another condition, such as a comparison with
a decimal literal ([DL-6](upstream/bugs/DL-6.json)), is refused with
`UnsupportedError` before any row is written.

### `openlineage` requires only what the checker proves

`Upstream.requires` takes a `sverify_contract` facet's claim only where the
checker proves it of the facet's exported plan: a SQL condition as the facet
writes it, over the dataset's schema, and a key or a row bound as the export
states it. A claim edited after the facet was written used to pass on its
label alone; it is now an assertion
([#3127](https://github.com/AlexanderNenninger/sverify/issues/3127)).
`Upstream.schema` reads a warehouse's type names as the warehouse names them,
by the dataset's namespace: BigQuery's `INTEGER` and `FLOAT` are 64 bits.

### `sverify check FILE.sql` reads the file's dialect throughout

`--schema` reads each type as the file's dialect names it, so in DuckDB's SQL
`INT8` is BIGINT, `INT` is INTEGER and `FLOAT` is REAL, where it used to read
Ibis's `int8`, `int64` and `float64` and prove a query under the wrong widths
([#3128](https://github.com/AlexanderNenninger/sverify/issues/3128)). A
type the dialect does not name, such as Ibis's `!int64`, is a usage error.
`--dialect spark` verifies the query as Spark's SQL, through Spark's lift,
where it used to verify the text as DuckDB's
([#3129](https://github.com/AlexanderNenninger/sverify/issues/3129)).

### A foreign key to an unread input, and a dash at a class edge in SQL

A transform's `requires` may name, in `references()`, any input the transform
takes, also one it doesn't read, as `verify(tables=)` already allowed (#3132).
The SQL lift reads a `-` that starts or ends a character class, as in
`REGEXP_MATCHES(phone, '^[a-z0-9-]+$')`, as the literal dash it is in every
engine, so the SQL form proves what the Ibis form does (#3131).

### Check SQL files with a comment after the last statement

`sverify check` accepts a trailing comment after a query's semicolon. A file
whose query reads no input table exits with a usage error (2)
([#3133](https://github.com/AlexanderNenninger/sverify/issues/3133)).

### ODCS aggregate rules name their aggregate; OpenLineage assertions on first read

`sverify.odcs.read` names the aggregate of a `sql` rule that bounds a `MAX`, a percentile or another aggregate instead of a count, as in `a rule on MAX(order_total), not on a count`, where it said `a threshold on a count`; the rule stays unread ([#3134](https://github.com/AlexanderNenninger/sverify/issues/3134)). It also parses each `sql` rule once, so a contract of 200 `COUNT(*) … WHERE` rules reads in 223 SQL parses instead of 423.

`sverify.openlineage.Upstream.assertions` holds the `sverify_contract` facet's unproved claims on its first read; before, they appeared only once `verified`, `why` or `requires` had been read ([#3134](https://github.com/AlexanderNenninger/sverify/issues/3134)).

`Upstream(..., assertions=...)` is no longer a constructor argument (breaking): `assertions` is a read-only property, and a list it returns is a copy.

### odcs.read lists rules on nested fields as unread

`sverify.odcs.read` used to drop a rule on a field of an object, or of an
array's items (`required: true` on `line_item.items.sku`, say), without
listing it, so `strict=True` passed a contract whose nested fields it never
checked. Each such rule is now in `ODCSContract.unread`, with the reason "a
rule on a nested field", and `strict=True` refuses it
([#3135](https://github.com/AlexanderNenninger/sverify/issues/3135)).

### A read-back report keeps an open measure open

- `Report.from_substrait` proves a stored plan again as `sverify.verify`
  does: where the plan has an open measure, a postcondition the proof covers
  for one of its results is unproved (`open_measure`), and the report keeps
  no column facts
  ([#3145](https://github.com/AlexanderNenninger/sverify/issues/3145)).

### sverify-dbt reads `quote: true` columns

`sverify-dbt check` reads a column dbt quotes (`quote: true`) by its name, so its
tests are checked like any other. A test whose condition sverify rejects now
leaves out that test alone; before, it stopped the check of the whole project
([#3159](https://github.com/AlexanderNenninger/sverify/issues/3159)).

### Snowflake integers in OpenLineage read as 38-digit decimals

A Snowflake dataset's `NUMBER`, `NUMBER(p, 0)`, `INTEGER`, `BIGINT` and the
other integer names are now read as `decimal(38, 0)` (or `decimal(p, 0)`),
which is what Snowflake stores. Ibis's type map read them as int64 or
narrower, so a precondition could be proved under bounds that a value past
int64 breaks (#3165).

### `sverify-dbt check` keeps its memory flat on large projects

`sverify-dbt check` no longer plans each model through a chain of views of the
models it reads, which grew without bound with a project's depth. On tuva (571
models) a check peaked above 10 GB per chunk of 150 models; it now peaks at
0.3 GB
([#3169](https://github.com/AlexanderNenninger/sverify/issues/3169)).

### sverify-dbt reads sources a macro names directly

A model that reads a source by its relation name rather than through `source()` (as Fivetran's `union_data` macro does) now has that relation's tests as preconditions, as if it had used `source()`. A name that no relation in the manifest has, such as a view a project's macro points at, is still refused ([#3170](https://github.com/AlexanderNenninger/sverify/issues/3170)).

### sverify-dbt types sources read from files

A source that dbt-duckdb reads from files (`meta.external_location`) and whose YAML gives no column types now takes its types from the file, as DuckDB reads it. Before, its models were refused for lack of column types. sverify-dbt reads only local files: a URL is still refused, with a pointer to `data_type` ([#3171](https://github.com/AlexanderNenninger/sverify/issues/3171)).

### An option without a basis unproves only the conditions it reaches

Under `semantics="duckdb"`, an option where DuckDB's profile differs from the
reference without a basis no longer unproves every postcondition and key of
the plan. It unproves those that read a column it can move, and every one
where it can choose the rows (through a filter, a join, a group key, an
`UNNEST`, a `DISTINCT` or a top-N). The others keep their proof. A list
aggregate (`array_agg`, `list`), whose NULLs DuckDB keeps, now leaves a
postcondition on the group column proved. An unproved condition's
`profile_open` and its reason name only the options that reach it.
sverify-dbt's sample project now proves the primary key of
`customer_revenue_by_category`, and `check` exits 0 on it. ([#3175](https://github.com/AlexanderNenninger/sverify/issues/3175))

### A pinned engine option no longer reads as an open one

- Under `semantics="duckdb"`, a postcondition the portable semantics proves
  and DuckDB's own profile does not now says which options DuckDB sets to
  another value, which the proof does not cover yet (such as `agg_nulls`:
  DuckDB's `list` and `array_agg` keep NULLs), apart from those where DuckDB
  may compute other values (such as `sum_order`). sverify-dbt's reasons name
  them too
  ([#3175](https://github.com/AlexanderNenninger/sverify/issues/3175)).

### sverify-dbt: one test never stops the check

A test sverify rejects as written, such as a `relationships` test whose `field`
is a list or a number, is now not checked, with sverify's reason, and the
check goes on. Before, it stopped the whole run with a usage error. A
`relationships` test whose `field` is a mapping is no longer read as its first
key, and a constraint whose `columns` is one string is that column, not its
letters ([#3181](https://github.com/AlexanderNenninger/sverify/issues/3181)).

### A key survives a join whose ON filters the right side

A conjunct of a join's `ON` that reads only the right side now filters the right input for the key analysis. A rank such as `row_number() = 1` in the `ON` of a left join makes `(email, sr)` a key of the ranked side, so `unique(sr, event_id)` of the left side proves through it, as it does with the filter in `WHERE` ([#3193](https://github.com/AlexanderNenninger/sverify/issues/3193)).

### sverify-dbt checks dbt_constraints' keys and foreign keys

sverify-dbt now reads the `primary_key`, `unique_key` and `foreign_key` tests of the [dbt_constraints](https://github.com/Snowflake-Labs/dbt_constraints) package as its test SQL checks them, composite columns included ([#3194](https://github.com/AlexanderNenninger/sverify/issues/3194)). A primary key is a key whose columns are never NULL; a unique key is a key that counts NULLs as one value, as the package's `GROUP BY` does; a foreign key is a precondition on a model's inputs, as `relationships` is. A `relationships` or `foreign_key` test with a `where` config is no longer assumed, since it checks only the rows it keeps.

### Checks that let some rows fail

- `sv.threshold(cond, passes=[...])` states a check with a threshold on its
  failing rows (Great Expectations' `mostly`, Soda's `*_count` and
  `*_percent`, dbt's `error_if` and `warn_if`) by its strict condition:
  `ensures` proves it by proving `cond`, and `requires` refuses it
  ([#3196](https://github.com/AlexanderNenninger/sverify/issues/3196)).
- `sverify.odcs.read` reads a rule with a threshold other than 0, or with
  `unit: percent`, as `sv.threshold`, where it listed it in `unread`. A rule
  that fails even when no row breaks it, such as `mustNotBeBetween: [0, 5]`
  on a count, stays unread.
- sverify-dbt proves a test with `error_if` or `warn_if` by its strict
  condition, and no longer proves one that fails with no failing row
  (`error_if: "< 5"`).

### Checks on a dataset as a whole

- `sv.DATASET_KINDS` lists the checks sverify refuses because they hold of a
  dataset as a whole, not of each row: aggregate statistics, row-count lower
  bounds, freshness against the clock and metrics of another dataset, each
  with a reason code
  ([#3197](https://github.com/AlexanderNenninger/sverify/issues/3197)).
- `sverify.odcs.read` refuses such a rule with its kind named, and its
  `Unread` carries the code as `kind`.
- sverify-dbt leaves such a test not checked with its kind named, and the
  code as `TestResult.reason`. It now names the kind of dbt-expectations'
  statistics (`expect_column_mean_to_be_between`, quantiles, distinct counts)
  and freshness tests, where it said it had no mapping.

### A USING key the join's left side holds twice is refused

The SQL lift refuses a USING or NATURAL join whose key names a column that more than one
earlier table holds, as DuckDB does: after `a JOIN b USING (k)`, `JOIN c USING (x)` could
join on `a.x` or `b.x`. Before, the lift read one of them, so sverify could prove a query
DuckDB won't run ([#3206](https://github.com/AlexanderNenninger/sverify/issues/3206)).
The message names the column; join with ON and name the table instead.

### Plugins name the engines whose Ibis backend gives each `now()` its own value

`ProfilePlugin.context_refused` names the engine fact saying the engine's Ibis
backend gives each `ibis.now()` and `ibis.today()` a value of its own, so the
context's one value would misstate the plan. Polars sets it, and `verify`
refuses them under its semantics or on its tables, citing the fact, as before
([#3239](https://github.com/AlexanderNenninger/sverify/issues/3239)).
`ProfilePlugin.context_native` is the plugin's own functions for the context,
which `to_sql` binds (see above). `PLUGIN_API` is 7: engine packages need the
same release.

### `ibis.now()` and `ibis.today()` read the context in `sv.sql` and incremental views

`sv.sql` over an Ibis table and an incremental view in Ibis read `ibis.now()`
and `ibis.today()` as the context's columns wherever `verify` does
([the context source](decisions.md#d80-environment-values-are-inputs-the-context-source)).
They used to refuse them, so a pipeline that called `now()` passed `verify` and
was then refused when it was planned or first refreshed. An Ibis view that reads
the context is recomputed on every refresh and says why, as a SQL view does. A
run of a plan that reads the context with nothing bound now says so. Under
Polars's semantics, or with tables bound to Polars, they stay refused
([#3254](https://github.com/AlexanderNenninger/sverify/issues/3254)).

### `plan_json` of an Ibis expression reads the context too

`plan_json` of an Ibis expression that calls `ibis.now()` or `ibis.today()` now
gives the plan `verify` checks, a scalar subquery over the context source,
instead of refusing it
([the context source](decisions.md#d80-environment-values-are-inputs-the-context-source)).
Under Polars's semantics it stays refused
([#3254](https://github.com/AlexanderNenninger/sverify/issues/3254)).

### `CURRENT_TIMESTAMP` and `CURRENT_DATE` are proved non-null

A query's `now()`, `CURRENT_TIMESTAMP`, `CURRENT_DATE` and `today()`, and
Ibis's `ibis.now()` and `ibis.today()`, are now proved never NULL, so an
audit column such as `current_timestamp as loaded_at` meets `not_null`.
The context source has one non-null row. The analysis now carries a lower
bound on a relation's rows (`Rel.minRows`), and a scalar subquery over an
input with a row keeps its value's nullability. Inputs of your own state no
lower bound, so a scalar subquery over them stays nullable
([#3255](https://github.com/AlexanderNenninger/sverify/issues/3255)).

### `to_sql` writes `CURRENT_TIMESTAMP` and `CURRENT_DATE`

`Report.to_sql` writes a plan that reads `CURRENT_TIMESTAMP` or `CURRENT_DATE`
for DuckDB and Spark. A first CTE, `sverify_context`, binds `now` and `today`
to the engine's own functions at their native types, so the SQL gives the time
of its own run, one value per statement, as the query did before sverify read
it. The writer needs the engine's fact to say the functions give one value per
statement and are never NULL
([duckdb-current-timestamp-per-statement](../engines/duckdb/facts/duckdb-current-timestamp-per-statement.json),
[spark-current-timestamp-per-query](../engines/spark/facts/spark-current-timestamp-per-query.json)).
Another dialect, a plan whose context type is not the function's (Ibis's
`ibis.now()` is a `timestamp` without a zone) and a plan written as more than
one statement are refused, naming the reason. `Report.run` still binds the
context itself, once per run
([#3256](https://github.com/AlexanderNenninger/sverify/issues/3256)).

### Spark SQL: the elementary functions, `power` and `CAST(BIGINT AS DOUBLE)`

The Spark SQL lift reads `sqrt`, `exp`, `ln` (and `log` of one argument), `log10`,
`log2`, `sin`, `cos`, `tan`, `asin`, `acos`, `atan` and `CAST(BIGINT AS DOUBLE)`
under `semantics="spark"`, each through the generated table with its own domain
behaviour ([spark-math-domain](../engines/spark/facts/spark-math-domain.json)).
`power` lifts under `semantics="portable"` only; under `"spark"` it stays refused
until a fact pins its domain behaviour. A two-argument `LOG(base, x)` stays
refused, since SQLGlot reads it as it reads `log10(x)`
([#3259](https://github.com/AlexanderNenninger/sverify/issues/3259)).

### Spark SQL lifts `sign` of a double

`sign(x)` and `signum(x)` of a `DOUBLE` now lift from Spark SQL, as Spark computes them:
`-1.0` or `1.0`, and NaN and either zero as given
([spark-sign](../engines/spark/facts/spark-sign.json), [#3259](https://github.com/AlexanderNenninger/sverify/issues/3259)).
`sign` of an integer, which Spark gives as a `DOUBLE`, stays refused.

### `sum` of integers and integer casts in Spark SQL

Spark's SQL lift reads `sum` of a `TINYINT`, `SMALLINT`, `INT` or `BIGINT`,
a `BIGINT` as Spark types it
([spark-sum-int](../engines/spark/facts/spark-sum-int.json)), and `avg` of a
decimal at Spark's `DECIMAL(p + 4, s + 4)`. Spark adds in 64 bits (or 38
digits for a decimal) and raises at a partial sum that passes them, which
depends on the order of the rows. The plan states the sums of the positive
and of the negative values, which pass the limit exactly where some order
does, and the report names that cause and its fact. A decimal `sum` past
`DECIMAL(28, s)` is read the same way instead of refused.

A `CAST` between integers raises where the value doesn't fit, as Spark's does
under ANSI ([spark-cast-int-narrow](../engines/spark/facts/spark-cast-int-narrow.json)).
A string constant cast to an integer is Spark's value, and refused where Spark
raises; a string column cast to an integer is refused, since Spark parses it
differently from the reference
([spark-cast-string](../engines/spark/facts/spark-cast-string.json)).

### Spark SQL reads decimal arithmetic, comparisons and keys

`sverify_spark`'s SQL front end reads `+`, `-`, `*` and `%` of decimals, typed as Spark types them, and raises past the result's precision as Spark does under ANSI mode ([#3261](https://github.com/AlexanderNenninger/sverify/issues/3261), [spark-decimal-arith](../engines/spark/facts/spark-decimal-arith.json), [spark-decimal-modulus](../engines/spark/facts/spark-decimal-modulus.json)). An integer beside a decimal counts as Spark counts it: an `INT` as 10 digits, a `BIGINT` as 20, a literal as its own ([spark-decimal-int-literal-digits](../engines/spark/facts/spark-decimal-int-literal-digits.json)). A decimal literal is typed by its unscaled digits, so `0.5` is a `DECIMAL(1, 1)`.

It also reads:
- negation up to 34 digits ([spark-decimal-negate](../engines/spark/facts/spark-decimal-negate.json));
- comparisons, `IN`, join keys and set operations where the common type fits 38 digits ([spark-decimal-compare-scale](../engines/spark/facts/spark-decimal-compare-scale.json));
- `GROUP BY`, `DISTINCT`, `min`, `max` and `ORDER BY` of a decimal.

A result past 38 digits whose scale is more than 6 stays refused, since Spark cuts its scale and rounds. So does `/` of a decimal, which waits for the reference's decimal quotient ([#27](https://github.com/AlexanderNenninger/sverify/issues/27)), and `avg` of a decimal, which waits for the lift of Spark's partial sums ([#3260](https://github.com/AlexanderNenninger/sverify/issues/3260)).

### A decimal column compared with a constant is checked faster on DuckDB

DuckDB now compares a decimal column with an integer or decimal constant that fits the column's type in that type (`x < CAST(1 AS DECIMAL(15, 2))`), where it rounded the column through `TRUNC`, `HUGEINT` casts and `//` for every row. The four `lineitem` conditions of tpch-q01 take 7 ms at 100,000 rows instead of 82 ([#3292](https://github.com/AlexanderNenninger/sverify/issues/3292)).

### A chain of `INT` sums writes linear SQL on Spark

The written SQL of a chain of 32-bit integer sums computes each narrowed operand
once, below the projection, so its size grows linearly with the chain. Each
narrowing used to repeat its operand four times, so `SELECT 1 + 1 + … + 1` with
ten terms wrote 36 MB of Spark SQL and Spark's parser ran out of heap. It now
writes 4 KB, with the same results and the same overflow errors
([#3298](https://github.com/AlexanderNenninger/sverify/issues/3298)).

### sverify-dbt's reference on the docs site

[What sverify-dbt reads](dbt-reference.md) lists the adapters, the condition each dbt test states, materializations, limits and the replay of dbt's suites, and the measurements on public projects join the site's dbt section. Sverify-dbt's README, its PyPI page, keeps install and a first check and links to the site ([#3319](https://github.com/AlexanderNenninger/sverify/issues/3319)).

### The docs site carries the sverify brand

The docs site shows sverify's mark, two sources joined into one plan and
routed to three targets, in a light and a dark version with a favicon of its
own. Headings use Space Grotesk, text Inter and code JetBrains Mono, served
from the site itself, so reading the docs sends no request to a font CDN. Links
are cobalt blue on a plain navbar, whose six entries fit one row on a laptop's
screen, with menus for the integrations and the concepts
([#3319](https://github.com/AlexanderNenninger/sverify/issues/3319)).

### A guide to checking a dbt project

[Checking a dbt project's tests and contracts](how-to-dbt.md) takes an analytics engineer from install to a first check of the sample project, the options and exit codes of `sverify-dbt check`, how each verdict maps to dbt's tests and the limits ([#3319](https://github.com/AlexanderNenninger/sverify/issues/3319)).

### A landing page for the docs site

The site opens on a page of its own (#3319): what sverify checks, shown on one
transform with its contract, its plan and its verdict, counterexample included;
the three ways in (Python, `sverify check` and `sverify-dbt`); the engines and the
tools sverify fits into; what a proof rests on, with the ledgers' counts; and the
install line. `python/README.md` stays the PyPI page.

### API reference for `sverify-dbt` and the engine packages

The docs site has a "Packages" section: the reference of `sverify-dbt`, `sverify-duckdb`, `sverify-polars` and `sverify-spark`, built from their docstrings. `sverify-duckdb`, `sverify-polars` and `sverify-spark` now declare an `__all__` (`PLUGIN`, `SETTINGS`, and the dialect constants `DUCKDB`, `SPARK` and `SPARK_CONF` in their `dialect` modules), and a test fails where a public name of a package has no docstring or no entry ([#3319](https://github.com/AlexanderNenninger/sverify/issues/3319)).

### A guide to adding an engine from outside

[Add an engine from outside](build-an-engine-plugin.md) shows how a package registers a `ProfilePlugin` under the entry-point group `sverify.profiles`: the `PLUGIN_API` check, the runner, dialect and profile, and the facts and tests. The API reference gets a "Plugin API" section for `ProfilePlugin`, `Setting`, `SQLFrontEnd` and `plugins` ([#3319](https://github.com/AlexanderNenninger/sverify/issues/3319)).

### The READMEs and PyPI pages carry the sverify brand

The PyPI pages of sverify, its engines and sverify-dbt show sverify's mark,
and their summaries say what sverify does: "Contracts and incremental views,
proved before they run, on DuckDB, Polars and Spark"
([#3319](https://github.com/AlexanderNenninger/sverify/issues/3319)).

### The repository is now AlexanderNenninger/sverify

The GitHub repository moved from `AlexanderNenninger/substrait-lean` to [`AlexanderNenninger/sverify`](https://github.com/AlexanderNenninger/sverify), and the docs from `alexandernenninger.github.io/substrait-lean/` to [`alexandernenninger.github.io/sverify/`](https://alexandernenninger.github.io/sverify/) (#3321). Old GitHub links redirect. The GitHub Action is `AlexanderNenninger/sverify@v…`; workflows that name the old repository keep working. The JSON schema identifiers (`$id`, `_schemaURL`) keep their old URLs, so files written before stay valid.

### `openlineage` verifies the SQL of other jobs

`openlineage.read(...).queries()` returns each query a job ran, from the `sql`
job facet and its input datasets' `schema` facets, for dbt-ol and Airflow
events; `sverify.verify` takes a `Query`, proves it with the front-end of its
dialect, and refuses a dialect sverify does not lift by name.
`openlineage.read(url)` reads the events a Marquez server holds
([#3330](https://github.com/AlexanderNenninger/sverify/issues/3330)).

### OpenLineage runs carry the standard `test` facet

A refresh's COMPLETE or FAIL event carries OpenLineage's `test` run facet
beside `sverify_contract`: one test per postcondition, `pass` when proved,
`pass` or `fail` with the run when checked on the data, `skip` when neither
([how-to](how-to-openlineage.md#events),
[#3330](https://github.com/AlexanderNenninger/sverify/issues/3330)).

### The JSON schemas are served on the docs site

The docs site serves the schemas of the OpenLineage contract facet, the
refresh report, the quarantine table, the command line's output and the
report at `schemas/<name>/<format>.json`, for every format each one reads
([#3330](https://github.com/AlexanderNenninger/sverify/issues/3330)). The
`$id`s and the facet's `_schemaURL` stay as they were.

### The ledger pages are tables a reader can scan

The docs site's ledger pages use the window's width ([#3342](https://github.com/AlexanderNenninger/sverify/issues/3342)).
The index lists every entry in pages of 50, with a filter, facets for kind, project, area
and status with their counts, sortable columns and the status and evidence of each entry as
chips. Each facts page opens with a table per area, and an id shows its fact beside the
tables. The coverage page gives each engine's items settled as a bar and the strongest
evidence of each item and engine, with its facts one click away. Without JavaScript each page
shows all of its rows.

### sverify-dbt suggest says which models were read

When `sverify-dbt suggest` has nothing to suggest and some models were refused, it now says how many models were read and need no test, and names the refused ones, instead of saying that nothing was read ([#3344](https://github.com/AlexanderNenninger/sverify/issues/3344)). "Nothing was read" is kept for a project whose every model was refused.

### The docs site describes the version it shows

The site renders the how-to pages (`docs/tasks.md` and the pages it lists) into
each version's build, after Getting started, and the landing page and Getting started
link them there instead of at GitHub's `main`. A release's site links the
repository's other files at the release's tag (`blob/v<version>/…`), so a
reader with that release installed sees the output it prints
([#3346](https://github.com/AlexanderNenninger/sverify/issues/3346)).

### Route lines say what nine more shims do

A route line used to print nine shims by their keys, such as `int sum
decimal` and `writer sort`. It now says what each one does, for example
"an integer SUM written over exact decimals" or "the group's rows sorted by
the writer". The nine are Polars's NaN-aware `MAX`, DuckDB's list
comparison and integer mean, Spark's integer sum and mean, its decimal cast
and negation, its sort before `FIRST`, `LAST` and list aggregates, and the
quantile guard every engine shares.

### Shim texts come from the checker

What a shim does, as a route line says it, is written once in the shim's row
of the engine's Lean table (`ObsRow.shimmed "<key>" "<text>"`), and the
checker's verdict gives it beside the shim (`"text"`). A report's routes keep
it as `shim_texts`. Each engine's line now carries its own text, whichever
plugins are installed. `Profile.shim_text` is gone: an engine profile from
outside sverify gives its shims' texts in its Lean rows
([#3381](https://github.com/AlexanderNenninger/sverify/issues/3381)).

### A missing engine raises `EngineMissingError`

A call that names an engine whose extra is not installed raises
`sverify.errors.EngineMissingError` (code `engine_missing`), with
`pip install 'sverify[<engine>]'` in its message. This covers running on the
engine, `verify` under its semantics, and now also `sverify.sql(...)` with
that engine's `semantics=` or `dialect=`, which raised `ValueError` before.
The error is an `ImportError` and a `SverifyError`, so handlers of the
`ImportError` `verify` and `connect` raised still catch it
([#3390](https://github.com/AlexanderNenninger/sverify/issues/3390)).

### The core imports no engine package

`sverify` no longer imports `sverify_duckdb`
([#3396](https://github.com/AlexanderNenninger/sverify/issues/3396)). A SQL
string's lift, and the context it reads, go through the installed front-end
of its dialect, `sverify.profiles.SQL_DIALECT` (DuckDB's). `Runtime` gains
four methods with defaults:
- `read`: a table format's files as Arrow rows. `Scan.to_arrow` calls it on
  the default engine's runtime.
- `ibis`: the Ibis backend of a connection's tables.
- `sink_writer`: the engine's writer of a Delta or Iceberg sink's Parquet
  files.
- `limits`: what the engine makes of `SVERIFY_MEMORY_LIMIT`.

Whether an engine reaches a Delta table's files in S3 is now its runtime's
`reads`. `Scan.attach` is gone, and DuckDB's
`sverify_duckdb.scan.attach_scan` views a scan. The core's sink writer
moved to `sverify_duckdb.sink`. `PLUGIN_API` stays 9: the new methods have
defaults.

### Engines run plans through the plugin API alone

An engine package runs plans with the same names an engine from outside
sverify can import
([#3396](https://github.com/AlexanderNenninger/sverify/issues/3396)):
- `sverify.engines` exports `Scan` and `EqualityDelete` beside `Native`. `Scan`
  gains `local()`, `local_path` and `widens`.
- `sverify.profiles` exports `PLUGIN_API`, `WEIGHT`, `MERGE_A`, `MERGE_B` and
  `Finite`. An engine checks `profiles.PLUGIN_API` against the revision it
  was built for.
- `sverify.engines.plan` adds `read_tables`, `rename_tables` and
  `engine_plan` for a runtime that takes a plan.
- `sverify.engines.parts` holds the parts store a runtime builds on
  (`PartsStore`, `Backend`, `Part`, `PartsState`, `Lazy`).

Each of these is outside the 1.x promise. `Scan.check_schema` is gone.
`import sverify.engines` no longer loads the engines until a name that
needs them is read.

### Engine packages write SQL and read plans with published names

A name two engine packages use is now published for plugins
([#3396](https://github.com/AlexanderNenninger/sverify/issues/3396), ruling 403,
amendment J):
- `sverify.profiles` exports the guard messages `MIN_MOD_GUARD` and
  `RANGE_GUARD`, and `DECIMAL_MOD_38`, the model's refusal of a decimal `%`
  past 38 digits.
- `sverify.sql_lift` exports what a dialect's translations build with: `E`,
  `fn`, `literal`, `RULES`, `IS_PREDICATES`, `read_once` and
  `SqlUnsupported`.
- `sverify.sql.core` exports `render` and `entry`, the generated lowering's
  templates.
- `sverify.engines.plan` adds `function_names`, `quantile_fraction` and the
  model's decimal types `sum_digits`, `avg_digits` and `mod_digits`.

Each of these is outside the 1.x promise. `PLUGIN_API` is now 12.
`import sverify.profiles` no longer loads pyarrow, and `import
sverify.engines.plan` loads the engines and the SQL writer only when a name
that needs them is read.

### An engine's refusals in its own package

What only DuckDB refuses now lives in `sverify-duckdb`
([#3396](https://github.com/AlexanderNenninger/sverify/issues/3396)).
`Profile.refuse` is called on each plan verified under a profile, whatever
its frontend; DuckDB's refuses `round(x, d)` of a double at the digits where
DuckDB 2.0.1 decides a midpoint otherwise. `Dialect.refuse_plan` is the
writer's limit, which the route check reports before anything runs; DuckDB's
refuses a `DECIMAL(38, 38)` cast to a string. In `sverify.sql.lowering`,
`render` and `table` name their engine's table, with no DuckDB default.

### A plugin's function list speaks only for its own engine

An installed plugin's list of functions grants them to its own engine and no longer takes a function from another engine. The standard functions (the model's and Substrait's extensions', less the black boxes) run on every engine that does not refuse them, the engine extras only on an engine that lists them, and any other name only on an engine that lists it ([#3653](https://github.com/AlexanderNenninger/sverify/issues/3653)).

### An engine's plugin in parts

An engine package's `ProfilePlugin` is made of the parts the engine brings
([#3396](https://github.com/AlexanderNenninger/sverify/issues/3396)), and
takes 11 fields in place of 33:

- a `Profile`: the checker, the probed versions, the settings, the
  translation and its shims, and the context facts;
- the `dialect` and the `sql` front-end, as before;
- a `Runtime` subclass: the engine's state store, whose class attributes are
  its runs, its settings reader and its version.

The functions the engine runs stay on the plugin. What a dialect writes for
the rows and the engine's own context functions are `Dialect.rows` and
`Dialect.context_native`. One engine has one record: a package's record
replaces a built-in one whole, and records of one engine are no longer merged
field by field. Where two installed packages register one engine, or an
engine's record does not load, sverify warns and refuses that engine's name
until one is uninstalled. `PLUGIN_API` is 8: engine packages need the same release.

### Plugin conflicts and sharding refusals carry codes

- Two installed engines that read one SQL dialect register neither
  front-end: reading the dialect raises, naming both, instead of one of them
  winning by registry order
  ([#3605](https://github.com/AlexanderNenninger/sverify/issues/3605)).
- A registry conflict raises `sverify.errors.PluginConflictError`
  (`plugin_conflict`), and `run_sharded`'s refusal is
  `sverify.errors.NotShardable` (`not_shardable`). Both are still
  `ValueError`s. A table whose dates the files' statistics leave unshown
  raises `UnsupportedError`
  ([#3623](https://github.com/AlexanderNenninger/sverify/issues/3623)).
- Where DuckDB's writer or runner is needed and the DuckDB engine is not
  installed, the error is `EngineMissingError` naming
  `pip install 'sverify[duckdb]'`
  ([#3624](https://github.com/AlexanderNenninger/sverify/issues/3624)).
- `profiles.runtime` reads each engine's package from the registry instead
  of loading the entry points again
  ([#3602](https://github.com/AlexanderNenninger/sverify/issues/3602)).
- `PLUGIN_API` is now 13: a plugin's `functions` grant names to its own
  engine only (ruling 409), so engine packages need the same release.

### The operations that group rows are the engine's

A `Runtime` that keeps an incremental pipeline's state now implements the
operations that group rows or match whole rows
([#3396](https://github.com/AlexanderNenninger/sverify/issues/3396)):
`consolidated`, `matching`, `split_matching`, `missing`, `weights_in`,
`duplicate_keys`, `duplicate_key_rows`, `key_counts` and `key_indices`, and
`row_count` for the engine's own handles. They're abstract in `sverify`,
which no longer writes DuckDB SQL for them. `sverify_duckdb.weighted.WeightedSQL`
implements them with DuckDB's SQL, unchanged. Polars's and Spark's stores use
it, and their `run` extras bring `sverify-duckdb[run]`. A runtime that only
runs plans leaves them abstract, and a refresh on its engine is refused by name.
Expanding a weighted table into its rows runs in pyarrow. `PLUGIN_API` is 9:
engine packages need the same release.

### Each SQL dialect states its own spellings and refusals

Each SQL dialect now states the functions it spells its own way and the ones it refuses (`Dialect.spellings`, `Dialect.refusals`), in place of per-engine entries in the core's function table ([#3611](https://github.com/AlexanderNenninger/sverify/issues/3611)). Snowflake's refusal of the bit shifts (not 64-bit) is now its dialect's. Spark's refusal of `atan2` names its reason, the sign of zero ([#3613](https://github.com/AlexanderNenninger/sverify/issues/3613)).

`PLUGIN_API` is now 14: an engine package without its dialect's `refusals` would lose refusals the core's table used to hold, so engine packages need the same release.

### A setting no longer lists its facts

`sverify.profiles.Setting` drops its `facts` field
([#3402](https://github.com/AlexanderNenninger/sverify/issues/3402)): each
fact's own `settings` field already names the settings it was probed under,
so the link is stated once, in the facts. An engine package builds a
`Setting` from its name, expected values, action, `affects` and `options`.
This is part of the same plugin API as the parts above, so `PLUGIN_API`
stays 8. The message for a setting that differs names the facts folder in
place of the first three ids: `duckdb's integer_division is True, and the
facts of semantics="duckdb" hold under False (the facts in
engines/duckdb/facts that name integer_division): …`.

### A refusal names its issue as a field

`UnsupportedError.issue` is the number of the open issue whose work would lift a refusal, or None where none does. The JSON of `sverify check --format json` carries it as `error.issue`. Before, the issue was only in the message, and a refusal with a hint left it out. `sverify.sql` now keeps the issue of a refusal it passes on: it used to raise the lift's refusal again with its message only ([#3410](https://github.com/AlexanderNenninger/sverify/issues/3410)).

### `cases` keeps more rows with a foreign key

`sverify.testing.cases` fixes a foreign key that matches nothing before it
drops the rows that break a precondition, so a row whose key broke a
condition can take a referenced row's values and stay
([#3422](https://github.com/AlexanderNenninger/sverify/issues/3422)).

### One DuckDB cursor per owner

The sink, the weighted SQL, the DuckDB engine and its store each keep one cursor of the process's DuckDB database, made at first use and dropped by `reset`, under the same locks as before. Results don't change ([#3396](https://github.com/AlexanderNenninger/sverify/issues/3396)).

### Spark SQL's refusals name #3499

A Spark SQL construct the lift doesn't read yet is refused naming
[#3499](https://github.com/AlexanderNenninger/sverify/issues/3499), which tracks the
remaining constructs, and no longer #866. The refusal's `issue` field, in the
CLI's JSON error too, is `3499`. A two-argument `log` in DuckDB SQL names no issue.

### An unbound `ibis.param` is proved for every value

`sv.verify` no longer refuses an `ibis.param` left unbound: it proves the
contract for every value of the parameter's type, NULL included unless the
type is non-null, and `Report.run(con, params={p: value})` binds it at each
run ([parameters](portable-semantics.md#parameters),
[the context source](decisions.md#d80-environment-values-are-inputs-the-context-source)).
A run refuses a missing value, a value of the wrong type or a key the plan
does not read before anything runs. The report's notes and counterexamples
show each parameter as `param1 (int64) = 5`. It runs on DuckDB, Polars and
Spark. `to_sql`, transforms, pipelines and sinks still refuse an unbound
parameter, as do the types `time`, timestamps with a time zone, `binary`,
arrays and intervals
([#354](https://github.com/AlexanderNenninger/sverify/issues/354)).

### `requires` keys a parameter's conditions by the parameter

`sv.verify(expr, requires={"orders": [...], threshold: [_ > 0]})` states a
condition on an unbound `ibis.param`, where `_` is the parameter. The
condition reads parameters only, the report lists it under `parameters`,
and each `Report.run` checks it on the binding before anything runs. A
precondition sverify infers on a parameter is suggested in that form
([parameters](portable-semantics.md#parameters),
[#354](https://github.com/AlexanderNenninger/sverify/issues/354)).

### `Table.sql` and `Backend.sql` are read in the backend's dialect

An Ibis expression built with `Table.sql` or `Backend.sql` is read in the SQL dialect of the engine its tables are bound to, under the semantics `verify` is called with. Before, sverify read every such string as DuckDB's SQL under `"portable"`. A backend whose engine has no SQL front-end, such as Polars, is refused with construct `function sql`, as are tables bound to two backends and a step verified under another engine's semantics than the backend's. Tables bound to no backend are read as DuckDB's SQL, as `sv.sql` reads them, and are refused the same way under semantics other than `"portable"` or `"duckdb"` ([#3577](https://github.com/AlexanderNenninger/sverify/issues/3577)).

The Ibis producer's refusals now fill `construct` for every operation, set `issue` to 60 where the operation is not mapped yet, and set `hint` where the refusal suggests a rewrite. They name the call you write (`host()`, `ibis.random()`) and end with a single suggested next step ([#3580](https://github.com/AlexanderNenninger/sverify/issues/3580)).

### `verify` proves a transformation fewer times

`verify` no longer proves a transformation a second time only to search for counterexamples: the first proof's report gets them, so a contract with an unproved postcondition and nothing to infer takes one proof instead of two. An inferred `IS NOT NULL` precondition is proved once where every one of them proves its postcondition. Reports are unchanged ([#3587](https://github.com/AlexanderNenninger/sverify/issues/3587)).

### A contract's plans agree on each table's column types

The checker refuses a request whose plans read one table with other column
types or nullability, as it refused one with another width
([#3604](https://github.com/AlexanderNenninger/sverify/issues/3604)). Before,
the first plan's schema stood for the table in every analysis. Requests built
by `verify` from one `schemas` dict were never affected; a request imported
with `Report.from_substrait`, or written by another producer, could be.

### An engine recognises its own fired checks

`ProfilePlugin.fired_check` says whether an error is one of the engine's
run-time checks firing, and returns the check's message without the value it
fired on ([#3614](https://github.com/AlexanderNenninger/sverify/issues/3614)).
A refresh holds a node whose check fired. Before this change, sverify
recognised only DuckDB's, Polars's, Spark's and Snowflake's checks, so on an
engine from outside a fired check failed the refresh as a crash. DuckDB,
Polars, Spark and Snowflake classify their errors as before. `PLUGIN_API` is
10: engine packages need the same release.

### Changed

- `import sverify.errors` and the command's `--help`, `--version` and
  `explain` no longer import Ibis, pyarrow and SQLGlot: `sverify.errors` loads
  each class from where it is defined on first use
  ([#3621](https://github.com/AlexanderNenninger/sverify/issues/3621)).

### A missing float fact gives no bound

An engine whose float facts are missing no longer gets an exact bound on its
elementary functions (`ln`, `log10`, `log2`, `log(b, x)`, the trigonometric
functions, `pow`, `atan2`)
([#3654](https://github.com/AlexanderNenninger/sverify/issues/3654)). The
checker's build now fails for an engine's rows or entry that leaves such a
function without a bound. An engine package from outside sverify must state
`sameLibm` in its `EngineProfile` rows and its `EngineEntry`, and give an
`elemUlps` entry for each function that isn't the reference's `libm`. Until it
does, its Lean sources don't compile. DuckDB, Polars and Spark report the same
bounds as before.

### `UnsupportedError.hint`, and `sv.sql` keeps the fields of the lift's refusal

`sverify.errors.UnsupportedError` has a `hint`: what to do instead, as the end of the message says it, where the refusal gives one. A refusal `sv.sql` raises carries the lift's `construct`, `sql` and `hint` as well as its `issue`, where it carried the message and the issue only ([#3682](https://github.com/AlexanderNenninger/sverify/issues/3682)).

### A double SUM, AVG or continuous quantile is an open place under exact zeros

Under `zeros="exact"` (and so `sv.equivalent()` with its defaults), a double
`SUM`, `AVG` or `QUANTILE_CONT` is an open place until a tie-down fixes its
zero, on every engine alike: the report names it in its open places, with the
projection that fixes it,
`CASE WHEN c = 0.0 THEN 0.0 WHEN isnan(c) THEN CAST('NaN' AS DOUBLE) ELSE c END`.
Polars and DuckDB now return their own zero there, where sverify used to
rewrite it to `+0.0`: Polars's `SUM` and `AVG` of zeros, and DuckDB's
`QUANTILE_CONT` and `MEDIAN` between zeros
([polars-sum-negative-zero](../engines/polars/facts/polars-sum-negative-zero.json),
[duckdb-minmax-zero-sign](../engines/duckdb/facts/duckdb-minmax-zero-sign.json)).
The native table reads of DuckDB and Spark read doubles raw, a `-0.0` and a
NaN's bits as the file holds them, where they used to read `-0.0` as `0.0` and
every NaN as one. Results compared up to one zero, the sinks' default, are unchanged (#3683).

### Spark reads object-store tables itself

Spark reads a Delta table on S3 with its own Parquet reader, on a local
session, a cluster and Spark Connect, instead of through Arrow in the driver.
The driver no longer opens a file's Parquet footer: columns are found by field
id or physical name, and Spark no longer refuses a file whose column types
differ from the table's. Spark reads the files at the table's types, as the
format's protocol has them written. A scan with a `where` on a
Connect or cluster session is still refused
([#3684](https://github.com/AlexanderNenninger/sverify/issues/3684),
[Spark](engine-spark.md#reading-tables-in-object-stores)).

### The report names how each input table was read

After `report.run(con, engine)`, the engine's route names how the engine read
each input table: `native` with its own reader (Parquet files, a table DuckDB
holds), `arrow` as an Arrow table sverify hands it, or `refused`, each with the
reason. `Route.read_routes` holds them, the report's JSON keeps them under the
route's `read_routes` key, and `report.details()` prints one `reads` line per table
([#3685](https://github.com/AlexanderNenninger/sverify/issues/3685)).

### A range guard before a cast is proved

`x BETWEEN 0 AND 100 AND CAST(x AS TINYINT) > 1` is proved: where the guard is
not FALSE, the column is NULL or in the range, so the cast after it fits. Before,
the cast was reported as an inferred precondition. The SQL and Ibis frontends
already ran the cast only where the guard holds
([D50](decisions.md#d50-the-frontends-lift-and-and-or-so-a-guard-protects-the-next-operand),
[#3686](https://github.com/AlexanderNenninger/sverify/issues/3686)). A pattern
guard before a string cast stays an inferred precondition.

### A sink's commit no longer lands on another application's commit

`DeltaSink` and `IcebergSink` commit only on the table version `contract()`
read. delta-rs and pyiceberg retried a failed commit on top of a commit
another application made in between, so the sink recorded its contract over
rows it never checked, and an Iceberg downstream node trusted that contract.
The write now raises `ConcurrentWriteError`, and the next refresh replaces
the table ([#3687](https://github.com/AlexanderNenninger/sverify/issues/3687)).

A `DeltaSink` or `IcebergSink` change that deletes rows finds them in the
files of the version `contract()` read: another process's compaction in
between raised a bare `KeyError` from a `DeltaSink` and now raises
`ConcurrentWriteError` ([#3745](https://github.com/AlexanderNenninger/sverify/issues/3745)).
A `DeltaSink` batch that changes no row of the node commits its record anyway:
the table then holds the state's epoch, where the next refresh used to
overwrite the whole table ([#3756](https://github.com/AlexanderNenninger/sverify/issues/3756)).

### A restart under other conditions no longer resumes rows it never checked

A restarted job resumed a node from its sink when the conditions that set rows
aside (`on_violation="quarantine"`) had changed, and recorded the new contract
over the stored rows, which broke it; an Iceberg downstream node proved its
`requires` from that contract. A sink's record now names those conditions,
with their policy, in a new optional field `conditions`, and a restart under
other ones computes the node again and replaces the table. Conditions under
the error and hold policies change no row and are established again at
restart, so adding a passing one still resumes. A condition without a stable
text (a callable) that sets rows aside makes the node compute at every
restart, and `started` says how to state it instead.

A record written before the field names no conditions: the first refresh
after the upgrade computes each stored node once, and `IcebergSource` proves
nothing from such a record, checking the node's `requires` on the data. A
resumed node also checks its `on_unproved="check"` postconditions on the
stored rows, as a fresh one does
([#3688](https://github.com/AlexanderNenninger/sverify/issues/3688)).

### The proof cache trusts only the user's own files

The proof cache's directories are created readable and writable by the user
alone, and a cache directory the user owns loses the write permission of
others. A cache directory another user owns is skipped with a warning, and an
entry another user owns or others may write is a miss, since whoever writes
the cache decides the verdicts. An entry copied to another request's name is a miss
([#3689](https://github.com/AlexanderNenninger/sverify/issues/3689),
[how-to-command-line.md](how-to-command-line.md)).

### Every double division on Polars takes the reciprocal's error bound

Polars divides a column by a length-1 divisor as `x * (1 / c)`, and the plan
doesn't show a divisor's length: a constant projected into a column reached
the division as a column, and its bound said the quotient was exact. Every
double division on Polars, IEEE division included, now takes the
reciprocal's bound ([polars-scalar-divisor](../engines/polars/facts/polars-scalar-divisor.json),
[#3690](https://github.com/AlexanderNenninger/sverify/issues/3690),
[#3691](https://github.com/AlexanderNenninger/sverify/issues/3691)).

- A Polars division by a column whose range includes 0 has no bound, so an
  exact float lens or a postcondition on it is unproved on Polars.
- `%` and `//` of doubles under `semantics="polars"` are refused, as they
  were by a literal: their `floor` jumps on a quotient an ulp off. They run
  on DuckDB and Spark.
- The mean of integers keeps its bound on every engine; on Polars the bound
  adds the division's error.

DuckDB and Spark are unchanged.

### Polars's `x ** n` carries its error bound

Polars computes `x ** n` with a literal integer `n` from 2 to 9 as `n − 1`
products, up to `n − 1` ulp from the reference's `pow`
([polars-ulp-arith](../engines/polars/facts/polars-ulp-arith.json),
[#3692](https://github.com/AlexanderNenninger/sverify/issues/3692)). Sverify
treated it as the reference's `pow`, so a filter on `x ** 3` next to its
threshold was verified while Polars kept other rows. Every `pow` on Polars
now takes that bound, and such a plan is refused on Polars. DuckDB and Spark
are unchanged.

### sverify-dbt skips only tests proved of the table dbt builds

`sverify-dbt check --selectors` listed some tests as skippable that hold of a model's SELECT but not of the table dbt builds from it. The tests of an incremental model under `merge` or `delete+insert` were skippable, though a `merge_update_columns`, a NULL in the key, `incremental_predicates` or rows of an older model version break them ([#3694](https://github.com/AlexanderNenninger/sverify/issues/3694)). A model's post-hook, which runs on the built table before dbt tests it, was not read ([#3701](https://github.com/AlexanderNenninger/sverify/issues/3701)). A non-blocking test (severity warn, or a threshold) of an incremental model was assumed by the models downstream ([#3693](https://github.com/AlexanderNenninger/sverify/issues/3693)).

The tests of an incremental model, of a model with a post-hook and of a model with another materialization than table, view or ephemeral are now listed as proved of its SELECT, and `dbt build` keeps running them. Downstream, such a test is a precondition only where it blocks `dbt build`.

### The dbt guide states when the `sverify_proved` selector holds

[How to check a dbt project](how-to-dbt.md#skip-the-proved-tests) now says what a build that excludes `sverify_proved` must do: check the compile of the same target and vars, select the upstream models and their tests (`+model`), and write the selector right before the build rather than commit it ([#3695](https://github.com/AlexanderNenninger/sverify/issues/3695)).

### sverify-dbt proves a Spark project's tests from Spark's own verdict

On a dbt-spark project, `sverify-dbt check` proved a test, and listed it as skippable, from the portable route's verdict while Spark's own profile left the model unproved (`Report.meaning`). A test now keeps the portable verdict only where Spark's profile leaves no option of the model open. Otherwise each test the portable route proves is not proved, with the reason `profile_open` and the options Spark's profile leaves open ([#3696](https://github.com/AlexanderNenninger/sverify/issues/3696)).

### sverify-dbt checks the query dbt runs when a CTE or column list renames an input

`sverify-dbt check` reads each `ref` and `source` by a bare input name. A CTE of the same name took that name over, so the check read the CTE where dbt reads the table ([#3697](https://github.com/AlexanderNenninger/sverify/issues/3697)). A column list on an input, `AS p(other, id)`, was dropped, so the check read the columns by their original names ([#3698](https://github.com/AlexanderNenninger/sverify/issues/3698)). Both could prove a test that fails. A CTE named like an input is now renamed, and an input keeps its column list.

### sverify-dbt reads a test as the macro dbt runs for it

`sverify-dbt check` read a test by the last part of its name, so a package's or project's own `not_null` was proved as dbt's, though it may check more ([#3700](https://github.com/AlexanderNenninger/sverify/issues/3700)). A test is now read as the macro dbt runs for it (`depends_on.macros`): dbt's own, dbt_utils', dbt_expectations' or dbt_constraints'. Any other is left to dbt, with the macro named. An argument written as Jinja, such as `values: "{{ var('statuses') }}"`, stays unrendered in the manifest, and an `accepted_values` list that is a string was read character by character; such a test is now left to dbt too ([#3699](https://github.com/AlexanderNenninger/sverify/issues/3699)).

### Security

- A secret's own text no longer reaches an error message. A value that
  holds `=`, such as padded base64, is one value and not a `KEY=value`
  field, a missing field's message lists names only where the backend has
  fields (OpenBao, a JSON object, `env:PREFIX_*`), and `Resolver` no longer
  quotes a value given in place of a reference
  ([#3703](https://github.com/AlexanderNenninger/sverify/issues/3703)).
- A recorded URI drops its userinfo also when the password holds `/`, `?`
  or `#` unescaped, and `sverify check` reports such a URI as inline
  credentials. An object store's path keeps an `@` it holds. `FlightSource`'s `repr` and errors show the location without
  userinfo ([#3704](https://github.com/AlexanderNenninger/sverify/issues/3704)).
- A token is not sent in clear to another host: the secrets backend's token
  over `http://`, a `FlightSource`'s over `grpc://` and `Lineage`'s API key
  over `http://` are refused (`SecretError`) unless the host is this
  machine. `SVERIFY_ALLOW_CLEARTEXT=1` lifts the refusal where the network
  itself is private. The search for `[tool.sverify.secrets]` stops at the
  repository's root
  ([#3708](https://github.com/AlexanderNenninger/sverify/issues/3708)).
- DuckDB's spill directory is made for this process alone, under a name
  nobody else can create first
  ([#3709](https://github.com/AlexanderNenninger/sverify/issues/3709)).

### The report names the checker behind its verdict

A report's JSON now records which `substrait-check` gave the verdict: its
`checker.sha256`, and `checker.source`, which is `env` for `SVERIFY_CHECKER`,
the distribution of an installed engine profile that names a checker, or
`bundled` for the wheel's own. A stored report or a CI artifact can be traced
to its checker, and no path is recorded
([#3705](https://github.com/AlexanderNenninger/sverify/issues/3705)).

### A Delta log can no longer point the native scan outside its table

The native scan of a `DeltaSource` read every file the table's log named,
also one outside the table's directory (`../other/part.parquet`, an absolute
path) or, for a table in an object store, in another bucket or on the local
disk (`file:///…`). Whoever could write a table's log could make a reader read
that reader's own files. The scan now reads only files under the table's
directory or in its bucket, and otherwise falls back to delta-rs's read
([#3706](https://github.com/AlexanderNenninger/sverify/issues/3706)).

### Security

- The repository has a security policy, [SECURITY.md](../SECURITY.md): what
  counts as a vulnerability and how to report one privately.
- The pipeline templates pin every third-party action to a commit, the
  credential actions among them, and the guides name the check action by
  release tag ([#3707](https://github.com/AlexanderNenninger/sverify/issues/3707)).

### Releases publish after every install check, engine packages first

A release uploads to PyPI only after its install checks pass, and uploads `sverify-duckdb`, `sverify-polars` and `sverify-spark` before `sverify` and `sverify-dbt`, which pin them. A failed upload no longer leaves a `sverify` on PyPI whose pins can't install ([#3713](https://github.com/AlexanderNenninger/sverify/issues/3713), [#3714](https://github.com/AlexanderNenninger/sverify/issues/3714)).

### Working links on every PyPI page

The PyPI pages of sverify-dbt, sverify-duckdb, sverify-polars and sverify-spark link into the repository with absolute links, which no longer 404, and each release pins all five pages' links to its tag, a patch release included. The five packages list their Python versions, platforms and development status, and link the docs site ([#3715](https://github.com/AlexanderNenninger/sverify/issues/3715)).

### Installing on musl Linux stops with a message

`pip install sverify` on musl Linux (Alpine), or on a glibc older than 2.17, finds no wheel and falls back to the sdist. Its build now stops at once with a message naming the supported platforms and `SVERIFY_BUILD_FROM_SOURCE=1`, instead of starting a full `lake build` ([#3716](https://github.com/AlexanderNenninger/sverify/issues/3716)).

### sverify-dbt: partly typed seeds, model versions, the selector and multi-model tests

- A seed whose `column_types` cover only some of its CSV's columns is refused with what to run (`dbt seed`, then `dbt docs generate`). Before, it was read as a table of the typed columns only, which failed contracts and refused readers with DuckDB's error ([#3720](https://github.com/AlexanderNenninger/sverify/issues/3720)).
- Each version of a versioned model is an input of its own, and the report names it as `ref('dim', v=2)`. Before, the versions shared one table, so a model reading a second version was refused ([#3721](https://github.com/AlexanderNenninger/sverify/issues/3721)).
- The `sverify_proved` selector names each proved test by its package and path, among tests only. Before, it named the bare test name, so `dbt build --exclude selector:sverify_proved` also skipped another package's test of that name and models in a directory of that name ([#3722](https://github.com/AlexanderNenninger/sverify/issues/3722)).
- A singular test that reads several models is listed once, under the project, as not checked, and counts in the summary and under `--fail-on unproved`. Before, it was missing from the result ([#3723](https://github.com/AlexanderNenninger/sverify/issues/3723)).

### `sverify.testing` checks keys exactly and meets every table condition

`assert_engines_agree` now fails when an engine's output has other columns
than the first engine's, and refuses a repeated engine. The test data's
`unique`, `references` and other table conditions compare doubles exactly, as
the engines do, so `1.0` and the next double are two keys
([#3733](https://github.com/AlexanderNenninger/sverify/issues/3733)).

`cases()` now meets `max_rows` and `non_overlapping`, and refuses a table
condition it cannot meet. It draws timestamps from minutes around 2024-01-01
as well, so a key's rows can follow one another
([#3734](https://github.com/AlexanderNenninger/sverify/issues/3734)).

### DuckDB and Polars profiles match what the engines compute

- DuckDB's `round` may round half to even (`round_even`), its integer `avg`
  returns a double, and its float division and modulus by zero give NULL when
  `error_on_division_by_zero` is off
  ([#3737](https://github.com/AlexanderNenninger/sverify/issues/3737),
  [#3738](https://github.com/AlexanderNenninger/sverify/issues/3738),
  [#3739](https://github.com/AlexanderNenninger/sverify/issues/3739)).
- Polars's error-side values are the ones Polars returns: `-MIN` and
  `MIN // -1` wrap, `ln(0)` is `-inf`, `x / ±0.0` is IEEE and `atan2` is
  defined everywhere ([#3744](https://github.com/AlexanderNenninger/sverify/issues/3744)).
- DuckDB fact prose now agrees with the table rows it cites
  ([#3742](https://github.com/AlexanderNenninger/sverify/issues/3742)).

### Spark's profile matches what Spark computes

- Spark's `round` may round half to even (`bround`)
  ([#3738](https://github.com/AlexanderNenninger/sverify/issues/3738)).
- Integer `power` and `log(b, x)` outside its domain are shimmed
  observations, a logarithm of zero is `NULL` (a new `on_log_zero` value),
  shift counts outside 0 to 63 raise as the reference does, and `x % 0.0` on
  a double is no longer modelled as a value Spark returns
  ([#3740](https://github.com/AlexanderNenninger/sverify/issues/3740)).
- The cast of a double to a decimal claims no bound against the reference
  ([#3743](https://github.com/AlexanderNenninger/sverify/issues/3743)).

### Polars and Spark read their state parts themselves

Matching rows, weights, deletes of missing rows, duplicate keys and row counts over a Polars or Spark state run on the engine's own frames, and only the rows the change names come back to the process. A state under a URI that only the executors reach, such as `hdfs://`, works for these checks too ([#3747](https://github.com/AlexanderNenninger/sverify/issues/3747)).

`Backend` gains the abstract method `duplicates`, so an engine's store built against the old interface no longer instantiates. `PLUGIN_API` is 11: engine packages need the same release.

### Incremental state: run directories and exact part statistics

Polars and Spark keep a process's state parts in a run directory of its own under `SVERIFY_STATE_LOCATION`, `run-<host>-<pid>-<id>`, removed at exit. The process holds a lock in it while it runs, and the next process on the same host removes that host's run directories whose lock no process holds, what a crashed one left in a directory ([#3748](https://github.com/AlexanderNenninger/sverify/issues/3748), [View state](how-it-works.md#view-state)). A pruned input copy adds up its equal rows when it is sealed, so it holds a row per distinct kept tuple ([#3757](https://github.com/AlexanderNenninger/sverify/issues/3757)). A state part's weight statistics are read from the weight column's own Parquet leaf, also when a struct or list column comes before it ([#3754](https://github.com/AlexanderNenninger/sverify/issues/3754)).

### Refresh: retries, held batches and content digests

- A refresh whose replan fails after a schema change takes back the rows its inputs took, so a retry applies the batch once ([#3749](https://github.com/AlexanderNenninger/sverify/issues/3749)).
- `on_violation="hold"` over a static source written to a sink holds the node and commits nothing, without a digest conflict ([#3755](https://github.com/AlexanderNenninger/sverify/issues/3755)).
- A static source's content digest hashes every column whatever their names; a sink recorded before this reads as other contents once, and the node is computed again ([#3753](https://github.com/AlexanderNenninger/sverify/issues/3753)).

### A table dropped and created again at the same version is read in full

A `DeltaSource` or `IcebergSource` dropped and created again with as many
commits as before is back at the version the pipeline holds. The refresh
called it unchanged and kept the old table's rows; it now reads the new table
in full and replaces them. A sink whose table was dropped and created empty
had no record, and the next refresh wrote only the latest change into it; it
now writes the whole table
([#3751](https://github.com/AlexanderNenninger/sverify/issues/3751)).

### Resume: a source's `where`, the current time, and why a resume failed

- A sink records each source's `where` with its table id, so a restart with another `where` computes the node and replaces the rows ([#3752](https://github.com/AlexanderNenninger/sverify/issues/3752)).
- A node that reads the current time writes its recomputed rows to its sink on every refresh ([#3752](https://github.com/AlexanderNenninger/sverify/issues/3752)).
- A resume from a sink that fails says why in the report: `computed: could not resume from <table>: <error>`. `Node.refresh` and `Group.refresh` list the sink's errors under Raises ([#3750](https://github.com/AlexanderNenninger/sverify/issues/3750)).

### A column alias list on a table renames its columns

`FROM t AS p(a, b)` renames `t`'s first columns by position, as DuckDB does,
and `verify` now reads the renamed columns. Before, it read each name as the
table's own column of that name, so a postcondition on a renamed column could
be proved about another one
([#3773](https://github.com/AlexanderNenninger/sverify/issues/3773)). A list
of more names than the table has columns is refused.

### The re-check route says why it is off

When `report.run` can't run a plan verified under an engine's semantics on
another engine, the reason for skipping the re-check route now says what is
true: a contract checked under an engine's semantics carries the
reference's verdict, which licenses no run on that engine. The route returns with native Polars runs
([#3811](https://github.com/AlexanderNenninger/sverify/issues/3811)). The
re-check no longer starts the checker to reach that answer.

### The report names the checker's host

A report's JSON records the host its checker ran on, as `checker.platform`
(such as `Linux-x86_64`) and `checker.libm` (such as `glibc 2.39`, or
`libSystem 15.2` on macOS)
([#3794](https://github.com/AlexanderNenninger/sverify/issues/3794)). A zero
error bound on an elementary function holds on that host only
([trusted base](trusted-base.md)).

### sverify-dbt skips no test in a project with pre-hooks or post-hooks

`sverify-dbt check --selectors` listed a test as skippable though a pre-hook could change the model's input after the input's tests ran. dbt runs a node's hooks right before and after it, and a hook may write to any relation ([#3801](https://github.com/AlexanderNenninger/sverify/issues/3801)).

In a project where any node has a pre-hook or post-hook, every proved test of the project is now listed as proved of its SELECT, and `dbt build` keeps running them. The report lists each hook with its node, and `--json` gives them under `hooks`. An `on-run-start` or `on-run-end` hook doesn't count.

### A double sum that overflows beside an infinity raises

A double `SUM`, `AVG` or window sum whose finite values overflow before an
infinity is added gave NaN on DuckDB and Polars, where the reference gives the
infinity. The run now raises "overflow to infinity" there, as it does for
finite values that overflow
([#3802](https://github.com/AlexanderNenninger/sverify/issues/3802),
[DuckDB](../engines/duckdb/facts/duckdb-sum-partial-overflow.json),
[Polars](../engines/polars/facts/polars-sum-partial-overflow.json)).

### A deprecation policy for 1.x

[Stability in 1.x](stability.md#deprecations) states how a public name goes
from 1.0 on: a deprecated name or form keeps working for at least two minor
releases and six months, warns with `sverify.errors.SverifyDeprecationWarning`
(a `DeprecationWarning`) naming its replacement, and gets a migration note in
[Upgrading](upgrading.md). The formats keep every key through 1.x, and the
engine extension point gets one minor release of notice, while
`sverify.engines.plan`, `sverify.engines.parts` and `Dialect`'s methods stay
outside the promise. A soundness or security fix may still change behaviour
without a deprecation. Nothing is
deprecated yet: until 1.0 a name may still go without notice
([#3820](https://github.com/AlexanderNenninger/sverify/issues/3820)).

### As-of joins run as each engine's own

- `sv.asof_join` and a lifted `ASOF JOIN` run as the engine's sorted as-of
  join on every engine: DuckDB's and Spark's `ASOF JOIN` and Polars's
  `join_asof`
  ([duckdb-asof-join](../engines/duckdb/facts/duckdb-asof-join.json),
  [spark-asof-join](../engines/spark/facts/spark-asof-join.json),
  [polars-join-asof](../engines/polars/facts/polars-join-asof.json)). Before,
  Polars and Spark compared each left row with every right row of its `by`
  group, and so did DuckDB for a join on doubles
  ([#3824](https://github.com/AlexanderNenninger/sverify/issues/3824)).
- Breaking: `sv.asof_join` has no `max_pairs`, and no run counts pairs or
  refuses a join for their number. Remove the argument
  ([Upgrading](upgrading.md#after-010)).
- A join with a `tolerance` runs on DuckDB as the plan's range join, which
  skips most pairs. Polars and Spark run their as-of join, then the
  tolerance's condition on each matched pair.
- On Polars and Spark a join with a `tolerance` runs where
  `on - tolerance` needs no check. `verify` names the bound on the `on`
  column that gives that; state it in `requires`.
- Breaking: a run that keeps the check of `on - tolerance` is refused on
  Polars and Spark, such as an `unverified=True` run of a plan with no bound
  stated. Before, it ran pairwise. On Spark the plan must also have no other
  runtime check left, assumed ones included, until the checker says per join
  that its tolerance needs none
  ([#3833](https://github.com/AlexanderNenninger/sverify/issues/3833)). The
  refusal names the `requires` line.
- A run that gives its rows as a sequence returns an as-of join's rows in the
  reference's order on DuckDB as well: by the matched time, latest first.
  DuckDB's `ASOF JOIN` path returned them in the left table's order.
- An engine refuses a join on a column type its as-of join is not probed on,
  such as a time of day: cast the column, or run on another engine. Before,
  such a join ran pairwise.
- At a tie on the right side an engine picks one of the tied rows, which may
  be another one than before. The report already says `deterministic` is
  false there.
- On Spark the join needs `spark.sql.join.asofJoin.enabled`, which is off by
  default in 4.3
  ([spark-asof-join](../engines/spark/facts/spark-asof-join.json)). Sverify's
  own session sets it. On your session, set it with
  `spark.conf.set("spark.sql.join.asofJoin.enabled", "true")`.
- A report's JSON keeps the key `run_checks.asof_max_pairs`, which is always
  null now.
- The checker protocol is now 5: `substrait-check` has a new mode,
  `--asof-sites`, and `--contract`'s `asof_checks` no longer carries the pair
  count's plan. A `substrait-check` built for an earlier version is refused at
  startup with a message to rebuild it.

### Polars checks run-time issues without Python

Polars's run-time checks no longer call Python for each batch. A row that
runs into an issue fails a native cast, which sverify raises as the same
error with the same message, on the streaming engine as on the in-memory one.
The checks of a plan cost about as much as the plan without them
([#3825](https://github.com/AlexanderNenninger/sverify/issues/3825)).

### Two messages match what the checks do

- A `CORR` column's report says that no precondition can state the variance bound yet ([#918](https://github.com/AlexanderNenninger/sverify/issues/918), after 1.0), where it said the run checks one.
- DuckDB's `quantile_interp` row states the count limit of 10¹⁴ and the refusal above 21 decimals, as the writer has done since [#900](https://github.com/AlexanderNenninger/sverify/issues/900), where it named a limit of 2⁵² ([#3826](https://github.com/AlexanderNenninger/sverify/issues/3826)).

### `find` from a computed or negative start is refused

- An Ibis `s.find(t, start)` now needs `start` to be a non-negative integer
  constant. A negative start has no agreed meaning: Ibis on DuckDB counts it
  differently from `verify`. The refusal message names two fixes: give the
  start as a constant, or slice the string before the `find`
  ([#3831](https://github.com/AlexanderNenninger/sverify/issues/3831)).
- [The Ibis frontend](portable-semantics.md#the-ibis-frontend) now lists the
  other places where `verify` differs from Ibis on DuckDB: time `truncate`,
  `date - date` compared with an interval, `<<` of a negative number, `corr`
  of one pair, `sign` of NaN, and `argmin` and `argmax` with NULLs.

### Docs: what a SQL front-end's lift returns

The API reference of `SQLFrontEnd` now lists every attribute of the lifted query that sverify reads (`context` and `partial_sums` beside `plan`, `schema` and `differences`) and says that `read` names a dialect SQLGlot knows. [Add an engine from outside](build-an-engine-plugin.md#registering-the-plugin) checks `sverify.profiles.PLUGIN_API`, as the engine packages do ([#3842](https://github.com/AlexanderNenninger/sverify/issues/3842)).

### A checker older than sverify is refused instead of misread

- The checker protocol is now 4. A `substrait-check` built for an earlier
  version is refused at startup with a message to rebuild it.
- A checker whose `--options` tables lack a key or an `agg_nulls` row that
  sverify reads is also refused.
- Before this change, a development checker built from an older commit
  answered with the same protocol and could lead the DuckDB writer to keep a
  NULL that `first`, `last` or `arg_min` should skip
  ([#3843](https://github.com/AlexanderNenninger/sverify/issues/3843)).
  Released checkers were not affected, since a release ships its own.

### Snowflake's engine package, in the repository and not yet published

`engines/snowflake/` holds `sverify-snowflake`: Snowflake's profile, shims and proofs, its own checker, and a runtime on a Snowflake connection. No workflow builds or publishes it yet, so `sverify` still writes Snowflake SQL from its own writer, as in 0.10 ([#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)).

### Docs: writing your own sources and sinks

[Writing your own sources and sinks](how-to-custom-io.md) shows a source (`read(since)`, `restore(cursor)`) and a sink (`write(change)`, `contract()`) of your own in a job that runs. It covers the batch kinds and cursors, what the report assumes and how `refresh(audit=True)` checks it, `from_query`, `from_frame`, `from_files` and `sink_from`, exactly-once writes and `keeps_retired`, resuming after a restart, and credentials. The section in [Delta Lake and Iceberg](how-to-table-formats.md) now points to it.

### Custom sources: relative paths and audit errors

- `from_files` reads a relative path, from the directory it named when the
  source was built. It raised "URI has empty scheme" before
  ([#3858](https://github.com/AlexanderNenninger/sverify/issues/3858)).
- When `refresh(audit=True)` finds that a `Source`'s batches miss rows, the
  `AuditError` names the source and the assumption it states (`assumes`),
  and tells you to fix the source. It blamed "the change feed" and pointed to
  sverify's issue tracker before.

### Custom sinks declare credentials, and a `Storage` counts

- `Sink` takes `credentials=`, as `Source` does, and both take a `Storage`
  besides secret names. `node.credentials()` and `sverify check` list it,
  and its `reads=` and `writes=` scope decides the `[scope]` warning
  ([#3858](https://github.com/AlexanderNenninger/sverify/issues/3858)).
- Breaking: sverify no longer reads an attribute named `storage_options` on
  a source or sink of your own. Such an object raises `TypeError` when its
  credentials are listed. Migrate by passing the same value as
  `credentials=`: `super().__init__(name, credentials=lake)` in place of
  `self.storage_options = lake`.

### Custom sinks can resume a restarted job

A custom `Sink` that sets `writes_atomically = True` and implements `contract()`
and `source()` resumes a restarted job from the rows it holds, as `DeltaSink`
and `IcebergSink` do, instead of computing the node again. The attribute
promises that each write commits its rows and its contract together and that
nothing else writes the table. Sverify reads the contract before and after
the rows and resumes only when the two agree. Sinks that don't set it work
as before ([#3858](https://github.com/AlexanderNenninger/sverify/issues/3858)).

### The SQL writer's refusals carry their `hint`

A refusal from the SQL writer (a value out of range, a malformed plan) sets `UnsupportedError.hint` to the fix that ends its message, as the lift's and the Ibis producer's refusals do; it was None ([#3891](https://github.com/AlexanderNenninger/sverify/issues/3891)).

### A view with a binary or map column says where its state is added up

No plan adds up the state of a maintained view with a binary or map column,
since sverify never compares such a column
([D67](decisions.md#d67-opaque-columns-a-kind-with-no-operations)).
The refresh adds the state up in the driver's memory and now says so with a
`SverifyWarning` that names the view, the column and its type. On a Spark
cluster or Spark Connect session, where that would pull the whole state
through the driver, the view is refused before any row is read. Spark refuses
a maintained view with a map column on any session, naming the column, since
Spark compares no map values
([#3906](https://github.com/AlexanderNenninger/sverify/issues/3906), ruling 438).

### Instants run on Spark

Spark runs a plan over an instant (a UTC-zoned timestamp, D53) as DuckDB and
Polars do: compared, ordered, grouped, joined, and taken by `MIN`, `MAX`,
`CASE`, `COALESCE`, `NULLIF` and `DISTINCT`. An instant is a `TIMESTAMP_LTZ`
on sverify's session, whose zone is UTC
([spark-time-zones](../engines/spark/facts/spark-time-zones.json)), and comes
back as `timestamp[us, tz=UTC]`. Before, Spark refused every UTC-zoned column
([#3912](https://github.com/AlexanderNenninger/sverify/issues/3912)).

### Exact double sums from the first refresh

- A maintained view's `SUM` and `AVG` of doubles are exact from its first
  refresh. The first refresh summed in the engine's order before, so values
  that cancel, such as `1e16` and `-1e16`, could give a different value until
  a change touched the group, and a new job could disagree with a resumed one
  ([#3920](https://github.com/AlexanderNenninger/sverify/issues/3920)).

### A checkout warns about a checker built from other sources

`substrait-check --sources` lists the sources the checker was built from. In a repository checkout, sverify compares them with the checkout's files once per process and warns, naming the first file that differs. An installed wheel says nothing ([#3843](https://github.com/AlexanderNenninger/sverify/issues/3843)).

### Table conditions keep their machinery private

The members that check and plan a table condition (`unique`, `references`,
`arrives_within`, `max_rows`, `rows_per`, `non_overlapping`) now start with
an underscore: `entry`, `on_state`, `batched`, `label`, `count_query`,
`settle`, `violating`, `plan_entry`, `per_key`, `capped_by`, `ensured` and
`check_batch`. They were never documented, and with the underscore they are
outside the 1.x promise
([#4003](https://github.com/AlexanderNenninger/sverify/issues/4003)). A
condition's text is the new `sv.label(cond)`, also the key of
`ConditionError.errors`, and a checked one's is `CheckedCondition.label`.

### A report read back from JSON keeps why a measure is open

A postcondition left unproved by an open measure (`QUANTILE_CONT`, a black
box) now carries its reason into the report's JSON as `open_measure`, and a
proved one carries `allowed`. `Report.from_json` reads both, so a report read
back gives the same reason and `why`
([#4004](https://github.com/AlexanderNenninger/sverify/issues/4004)). The
format stays 6: a reader of an earlier sverify ignores the new keys.

### The checker's profile label is compared under every semantics

`verify` compares the label of the profile the checker's verdict is under as the answer arrives, under every semantics. A verdict labelled with another profile raises `ValueError`, where under `semantics="portable"`, `"duckdb"` or `"substrait"` it was accepted before ([#4005](https://github.com/AlexanderNenninger/sverify/issues/4005)).

### Window aggregates over a RANGE frame need no key

A window's `MIN`, `MAX`, `SUM`, `AVG` or variance over the whole partition, or
over a `RANGE` frame (SQL's default frame under an `ORDER BY`, as in a running
`SUM(v) OVER (ORDER BY t)`), gives the same rows however its ties are broken,
as `RANK` and `DENSE_RANK` already did. Such a window over an input with no
key, a `UNION ALL` for instance, is now deterministic, and the report drops its
"rows may tie" note. A `ROWS` frame still depends on ties
([#471](https://github.com/AlexanderNenninger/sverify/issues/471)).

### Suggested preconditions for products and sums

An unproved postcondition such as `_.total >= 0` on `qty * price` now suggests
`qty >= 0` and `price >= 0`, where it suggested `qty = 0` before. A factor that
the preconditions keep on one side decides the other factor's range. A `SUM`
of values of one sign keeps that sign, so `SUM(x) >= 0` suggests `x >= 0`.
Where several ranges would do, the report shows one, and like every suggestion
it is shown only after a proof with it pinned
([how-to-contracts.md](how-to-contracts.md),
[#663](https://github.com/AlexanderNenninger/sverify/issues/663)).

### The pipelines template installs DuckDB, and keeps its Substrait plans

The pipelines template's `requirements.txt` now installs `sverify[delta,duckdb]`:
with `sverify[delta]` alone, its `refresh` and its own tests stopped at "no
engine that runs plans is installed". Its `check` workflow uploads the
Substrait plan of each node as the `substrait-plans` artifact, which the run
wrote and then dropped
([#755](https://github.com/AlexanderNenninger/sverify/issues/755)).

### A correlated scalar subquery from Ibis is checked

The Ibis producer reads a correlated scalar subquery of `count`, `sum`, `mean`, `min`
and `max` whose table is filtered by equalities with the outer table's columns, such as
`t.filter(t.amount > p.filter(p.name == t.name).amount.mean().as_scalar())` with
`p = t.view()`. It becomes the left join with the aggregates grouped by the keys that the
SQL lift writes for the same SQL, under the same rules: `count` reads 0 where no row
matches, and a non-equality on the outer table or float keys are refused by name
([#813](https://github.com/AlexanderNenninger/sverify/issues/813)). ANY and ALL stay
refused. As for any mean of doubles, an engine runs the filter only as an exact compare,
`t.qty * g.qty.count() > g.qty.sum()`
([float-bounds.md](float-bounds.md#what-a-postcondition-on-a-double-asks-of-the-route)).
An integer `sum` of a correlated subquery no longer refuses while `verify` writes its hint.

### Spark SQL reads decimal columns, their sum and casts to a decimal

`sverify_spark`'s SQL front end reads `DECIMAL` columns, `sum` of a `DECIMAL(p, s)` up to `p = 28`, and `CAST` of a decimal or an integer to a `DECIMAL` at the same or a wider scale ([#866](https://github.com/AlexanderNenninger/sverify/issues/866)). The sum is exact and typed as Spark types it, `DECIMAL(min(38, p + 10), s)`, and a sum or cast past its type raises, as Spark does under ANSI mode ([spark-sum-decimal](../engines/spark/facts/spark-sum-decimal.json), [spark-cast-decimal](../engines/spark/facts/spark-cast-decimal.json)). A wider decimal's `sum` stays refused, since Spark may raise on a partial sum past 38 digits, and so does a cast to a smaller scale, which rounds. Decimal arithmetic, comparisons and keys wait for the next slice.

### A proposed plan is confirmed by #958's normal form

`propose_rewrite` and `substrait-check --confirm` confirm a proposed plan whose joins are reordered, whose conditions moved between joins and filters, or whose projections are nested otherwise, when a proved normal form shows it gives the transformation's rows up to their order ([#958](https://github.com/AlexanderNenninger/sverify/issues/958)). A bare plan is `Script(steps=(), plan=...)`. The answer's `proved_by` names `normal-form`, and the plan returned is the proposed one.

### Added

- [CONTRIBUTING.md](../CONTRIBUTING.md) says what helps sverify most:
  counterexamples, field reports from real projects, audits of its claims,
  engine facts from fuzzing and probes, and runs of the GitHub Action in your
  CI. Issue forms for a counterexample, a field report and an audit finding
  go with it.

### Changed

- Postconditions, keys and column facts of a plan with an open measure are
  proved on every result the reference allows: a `QUANTILE_CONT` may give any
  double between its neighbours, and a black box any order's value. A bound on
  a median, a key beside an `entropy` and a count's NOT NULL beside a quantile
  stay proved, and a postcondition's `allowed` is now always its `proved`.

## 0.10.1 (2026-12-09)

Fixes for Polars runs. Upgrading recomputes every incremental sink once.

### Wrong rows from Polars runs of chained joins and windows

- A Polars run of a plan with three or more chained left joins could give a
  right table's values to the wrong rows, with a proved verdict; semi and anti
  joins over such a chain could keep the wrong rows. This affected 0.10.0,
  where the result needs no order. Run such plans again
  ([#3072](https://github.com/AlexanderNenninger/substrait-lean/issues/3072)).
- A Polars run with several `STRING_AGG` or variance windows over rows that
  tie on the window's order could give a row another row's values, with or
  without a join. Run these again too.
- Sinks written by 0.10.0 are recomputed for you: the first refresh after the
  upgrade recomputes every incremental sink once, on every engine and not only
  Polars, and names #3072 as the reason.

### Polars refuses sorts on struct keys

- A Polars run of a plan that sorts by a struct column, in an `ORDER BY`, a
  window's order or an ordered `first`, `last` or `array_agg`, could keep
  other rows than the reference where a struct field is NULL: Polars sorts
  the NULL field first, the reference last. The verdict said proved. Polars
  now refuses such a sort, as it already refused list keys
  ([#3098](https://github.com/AlexanderNenninger/substrait-lean/issues/3098)).

## 0.10.0 (2026-12-06)

Polars and Spark verify under their own profiles, with more of their functions proved through the generated lowerings, Polars 2.2 is the supported Polars, and Spark SQL is read as input. Two changes need a job to act:

- `verify(semantics="polars")` and `semantics="spark"` give the verdict under the engine's own profile, and `ProfilePendingWarning` is gone.
- The `polars` extra installs `polars>=2.2,<2.3`; a run on Polars 2.1 raises `EngineVersionError`.

The check action is referenced by this release's tag, `AlexanderNenninger/substrait-lean/distribution/github-action@v0.10.0`, and refuses an older sverify.

### The checker decides what a rerun reproduces

The rerun check (`reproducible=` on a run, a refresh or a sink) is decided by the checker now, in one Lean function (`Realize.rerunCheck`), and Python only words its answer. The report keeps the checker's answer for the sinks' default; a stated `reproducible=` asks the checker once per plan and lenses in a process, and stated tolerances compare exactly against the plan's bound ([#1071](https://github.com/AlexanderNenninger/substrait-lean/issues/1071)).

Fixes:

- A rerun that must reproduce exact doubles (`sv.equivalent()`, `rows="sequence"`) of a double `SUM` or `AVG` with no bound on its distance to the reference passed on a test before, though two runs may differ in the last bits. It is refused now, as a postcondition is since [#2486](https://github.com/AlexanderNenninger/substrait-lean/issues/2486), naming the sinks' default (`floats="plan"`) and a tolerance with a row cap as the ways through.
- A stored report without its contract (one read back from JSON) refuses a stated `reproducible=` other than the sinks' default with "verify the plan again"; the default is still answered from the report.

### A pipeline stores only the columns its views read

A pipeline's stored copy of an Arrow-fed source now keeps only the columns its views and preconditions read. Rows equal on those columns are stored once. That cuts the stored input of a join by 25–30%. DuckDB's store drops the other columns, and Polars's and Spark's Parquet parts store them as NULL. A view added after the first refresh that reads a column the store no longer keeps is refused; add every view before the first refresh ([#1329](https://github.com/AlexanderNenninger/substrait-lean/issues/1329)).

### A pipeline reads in-memory sources in place

A pipeline no longer keeps its own copy of a `StaticSource`'s table, or of a `sverify.io` source's (`from_frame`, `from_query`, `from_files`, `FlightSource` and your own). It reads the source's table at the version it consumed, whose deletes the source already checked against the table it holds, and after a `replace`, or once the source's log has dropped the batches in between, it diffs the new table against that version. A refresh whose change does not start at the version the pipeline holds is refused. Each source's line in the refresh report now says how the pipeline holds it (read in place, read as its files, or kept as an input copy) and why ([#1329](https://github.com/AlexanderNenninger/substrait-lean/issues/1329)).

### Runs leave the row order open where the observation does

`Report.run` on DuckDB and Polars numbered the rows to keep the reference's order unless the report was exact. Under a lens whose `rows` isn't `"sequence"` (the default), the order is open in the reference, so a run now writes no numbering: the ties of a sort, the rows a `LIMIT` keeps among them, and the order of joins, groups and `DISTINCT`s come as the engine gives them. On homelab at 10⁷ rows a top-N over ties runs 5–6× faster on DuckDB, a window over ties 3.6–3.8× faster, and a Polars join 7× faster (`docs/optimizations.md`, "The row ordinal"). `rows="sequence"`, and a `reproducible=` that reads the order, keep it. A margin check over a `LIMIT` or a window over ties keeps it for its run, and the route's `warnings` say why ([#1787](https://github.com/AlexanderNenninger/substrait-lean/issues/1787)).

### `%` of decimals is read

Sverify reads `a % b` of two decimals, or a decimal and an integer: the
remainder of the two values at the larger scale, with the dividend's sign
(`-7.50 % 2.0` is `-1.50`), of type
`DECIMAL(min(p₁ − s₁, p₂ − s₂) + max(s₁, s₂), max(s₁, s₂))`. A zero divisor
raises. It runs on DuckDB, Polars and Spark, and DuckDB SQL's `%` of decimals
lifts in DuckDB's own result type. Where an operand at the larger scale needs
more than 38 digits, DuckDB computes a `DOUBLE`, so Sverify refuses it and
names the cast that fits
([#1941](https://github.com/AlexanderNenninger/substrait-lean/issues/1941)).

### A double with no bound is not exact either

A plan whose result has a double with no bound on its distance to the reference (a `SUM` or `AVG` without `sv.max_rows`) was tested on every engine under `sv.equivalent(floats="exact")`, while a bound above zero was refused. It is refused now, naming `floats="plan"`, a row cap and `unverified=True` as the ways through. A tolerance in ulps is rounded up, and a plan with an unbounded column gets no plan tolerance ([#2486](https://github.com/AlexanderNenninger/substrait-lean/issues/2486)).

### Struct casts are documented as refused

[Nested values](nested-values.md#struct-casts) says that a cast to a type holding a struct is refused, names the workaround (cast the fields, or build the struct in SQL) and links the plan for pairing by name after 1.0 ([#2503](https://github.com/AlexanderNenninger/substrait-lean/issues/2503)).

### A zero result is the engine's own member of the class

Sverify promises a double's zero up to its sign, and an engine may give either `0.0` or `-0.0` (ruling 301). Runs no longer rewrite the zeros an engine gives:

- On Polars, a sum, difference, power, `MIN` or `MAX` of doubles, and a group's key, come as Polars gives them. Before, a written shim gave IEEE's sign or `0.0`. A double `SUM` or `AVG` whose sum is a zero gives the reference's `+0.0` on every path, grouped, ungrouped or a window, whatever the thread count ([#3029](https://github.com/AlexanderNenninger/substrait-lean/issues/3029)).
- On DuckDB and Spark, `MIN`, `MAX`, `QUANTILE_DISC` and keys of doubles come as the engine gives them. DuckDB's `QUANTILE_CONT` still prints `0.0`.

The results are the same up to the zero's sign, and Polars's arithmetic runs faster. A rerun compared under `sv.equivalent(zeros="exact")` is now refused where the engine's zero may change from run to run: `MIN`, `MAX` and keys of doubles, and on Polars `+` and `-` of doubles. `zeros="canon"` meets them. A tie-down above a `MIN`, `MAX` or `QUANTILE_DISC`, for example `CASE WHEN x = 0.0 THEN 0.0 WHEN isnan(x) THEN CAST('NaN' AS DOUBLE) ELSE x END`, fixes the member on the engine, and such a plan reruns under `zeros="exact"` ([#2785](https://github.com/AlexanderNenninger/substrait-lean/issues/2785), [#2510](https://github.com/AlexanderNenninger/substrait-lean/issues/2510)).

### What an engine runs, and a second branch of its soundness (D77)

An engine runs the plan sverify writes for it: the plan with its aggregate shims and stated sort
placements, its expressions lowered. On Polars and DuckDB, a plan whose lowered expressions reach
only entries exact under Lean's own functions, and whose options each have a basis, now has a
theorem about that run itself: its result is one the engine's approximate table allows
([D77](decisions.md#d77-what-an-engine-runs-and-what-its-soundness-states),
[#2539](https://github.com/AlexanderNenninger/substrait-lean/issues/2539)). Every other plan keeps
the earlier statement about the engine's model. No verdict changes.

### Polars's keys hold the two zeros as one

Polars's profile now states that `-0.0` and `0.0` are one key at joins, `group_by`, `unique` and window partitions, as probed on Polars 2.1.0 in memory and streaming (`polars-join-float-keys`). A plan whose doubles reach those keys, such as a count of distinct rows, is now exact on Polars, where it was observed up to one zero before. Which zero a streaming group keeps still varies from run to run, so a rerun matches up to one zero. The facts `duckdb-float-keys` and `spark-float-keys` record the same for DuckDB and Spark ([#2539](https://github.com/AlexanderNenninger/substrait-lean/issues/2539)).

### The checker writes every sort key's NULL placement

`substrait-check --write`, and every plan the checker hands an engine, now write a sort key that leaves its NULL placement open (`SORT_DIRECTION_UNSPECIFIED`, or no direction) or that is clustered (`SORT_DIRECTION_CLUSTERED`) as `SORT_DIRECTION_ASC_NULLS_LAST`. That is the placement the reference reads it with, and a clustered key is sorted. Before, such a key was echoed back. The SQL and Polars writers now receive only stated keys. A plan built by hand with an open key is stated on its way to `sverify.engines.run`, `to_sql` and `run_plan`, and its results are unchanged. A writer handed an open key directly raises an internal error that asks for a bug report ([#2539](https://github.com/AlexanderNenninger/substrait-lean/issues/2539)).

### A window's and an ordered aggregate's sort read each profile's NULL placement

Sverify's model of an engine now reads `null_order` at a window's `ORDER BY` and at an ordered
aggregate's (`string_agg`, `first`, … with `ORDER BY`), as it does at a plan's `ORDER BY`.
The option dependency report (`--dependencies`) and the transfer check list it there. Each
engine's registry entry states the relational options where its table says more than the model
reads, and `--options` prints that list as `unmodelled`: Polars's `zero_sign` at keys is on it
until its fact is probed
([#2539](https://github.com/AlexanderNenninger/substrait-lean/issues/2539)).

### Argmin and argmax route to Polars and Spark

A verified `argmin` or `argmax` now runs on Polars and Spark, as an ordered `first` ([#2540](https://github.com/AlexanderNenninger/substrait-lean/issues/2540)). Before, the route refused it as DuckDB-only, though both engines ran the plan.

### Smaller SQL for integer division by a constant

Integer `/` and `%` by a constant other than 0 are written without a zero check on Spark and Snowflake. The check repeated the dividend, so calendar arithmetic, which nests them, gave SQL that grew exponentially: a date from columns was 175 KB of Spark SQL and is now 43 KB ([#2540](https://github.com/AlexanderNenninger/substrait-lean/issues/2540)).

### Polars runs group_concat, first and last

Polars runs `group_concat`, ordered or not, and `first` and `last` with or without an order, so also `arbitrary`, `distinct(on=)`, `argmin` and `argmax` ([#2540](https://github.com/AlexanderNenninger/substrait-lean/issues/2540)).

### Polars runs `regexp_extract` and `regexp_replace`

Polars runs `regexp_extract` and `regexp_replace` (Ibis `re_extract`, `re_replace`) with a constant pattern, as DuckDB does: `''` where nothing matches, and the replacement's `\1` and `\\` as the reference reads them ([polars-regex](../engines/polars/facts/polars-regex.json), [#2540](https://github.com/AlexanderNenninger/substrait-lean/issues/2540)).

### Polars runs more casts and time arithmetic

Polars runs `try_cast` of a double or an integer to an integer, a date's midnight as a timestamp, a timestamp plus a column interval, the difference of two timestamps in a unit, and a time of day plus an interval (wrapping past midnight) or truncated ([#2540](https://github.com/AlexanderNenninger/substrait-lean/issues/2540)).

### Polars runs variances and group_concat over a window

Polars runs `var` and `std` over a window, over the whole partition or a ROWS frame with an offset at both ends, and `group_concat` over such a ROWS frame ([#2540](https://github.com/AlexanderNenninger/substrait-lean/issues/2540)). Each frame's variance is Polars's grouped `var` of the frame's values. A frame that grows with its partition, from or to its end, is refused on Polars: its values are quadratically many.

### Median and continuous quantiles run on Polars and Spark

`median()` and `quantile(q)` (SQL `median`, `quantile_cont`) of numbers now run on Polars and Spark, where they ran on DuckDB only. Each engine's own interpolation gives NaN beside a `-∞` and `+∞` where the difference of two finite values overflows, so the written plan takes the exact neighbours of `(n − 1)·q` from the group's sorted values and corrects those two cases back to a neighbour, a value the reference allows (`Shim.quant_diff_guard`). `-∞` beside `+∞` raises, as on DuckDB ([#2540](https://github.com/AlexanderNenninger/substrait-lean/issues/2540)).

### Polars and Spark run the discrete quantile and mode

Polars and Spark run `quantile_disc`, so also the `median` and `quantile` of strings and dates, and `mode`, of a column or an expression ([#2540](https://github.com/AlexanderNenninger/substrait-lean/issues/2540)). The quantile takes the value at ⌈n·q⌉ of the sorted values, exactly for integers past 2^53 too. `mode` gives the smallest of the most frequent values. A `mode` sorted by anything other than its own value is refused. The continuous quantile and the `median` of numbers stay DuckDB's until a guard covers infinite neighbours.

### Spark runs TRY_CAST to integers, dates as timestamps, interval arithmetic with columns and string comparisons

Spark runs `try_cast` of a double or an integer to an integer, a date cast to a timestamp (and so to text), the difference of two timestamps as a number (Ibis `delta`), a timestamp plus a column's count of an interval, and `<`, `BETWEEN`, `greatest` and `least` of strings and booleans, in code point order ([spark-string-order](../engines/spark/facts/spark-string-order.json)). `try_cast` of a string stays on DuckDB: it is DuckDB's own parse ([#2540](https://github.com/AlexanderNenninger/substrait-lean/issues/2540)).

### Spark runs covariance and correlation

Spark runs `cov` and `corr` (SQL `covar_samp`, `covar_pop`, `corr`) with its own Welford co-moment, within the bound sverify proves for it, and with the reference's NULL cases ([#2540](https://github.com/AlexanderNenninger/substrait-lean/issues/2540)).

### Spark runs first, last and ordered lists

Spark runs `first` and `last`, with or without an order, so also `arbitrary`, `distinct(on=)`, `argmin` and `argmax`, and `collect` with an order ([#2540](https://github.com/AlexanderNenninger/substrait-lean/issues/2540)).

### Spark runs `regexp_extract`, `regexp_replace`, `md5` and `sha256`

Spark runs `regexp_extract` and `regexp_replace` (Ibis `re_extract`, `re_replace`) with a constant pattern, as RE2 reads it: `.`, `$` and `\s` are written so Java matches as RE2 does, and a first-match replace works although Spark's replaces every match. Spark refuses the two shapes where Java and RE2 differ on an empty match: a repeated group that can match `''` around a capture, and a global replace whose pattern can match `''`. `hexdigest('md5')` and `'sha256'` run as `md5` and `sha2(…, 256)` ([spark-regex](../engines/spark/facts/spark-regex.json), [spark-digests](../engines/spark/facts/spark-digests.json), [#2540](https://github.com/AlexanderNenninger/substrait-lean/issues/2540)).

### Spark runs group_concat

Spark runs `group_concat` (SQL `string_agg`), ordered or not, grouped or over a window, with its own `string_agg`: NULLs skipped, NULL without values, and the strings in the measure's order ([spark-string-agg](../engines/spark/facts/spark-string-agg.json), [#2540](https://github.com/AlexanderNenninger/substrait-lean/issues/2540)).

### Spark runs times of day

sverify's Spark session now sets `spark.sql.timeType.enabled`, and Spark runs plans with a time of day (`TIME`): a timestamp's time, its parts, comparisons, a time plus an interval (wrapping past midnight, where Spark's own `TIME + INTERVAL` raises) and truncation. On a Spark session of your own, a plan with a time of day needs the setting, and sverify refuses the run before it starts with the line that turns it on: `spark.conf.set("spark.sql.timeType.enabled", "true")`. A plan without a time of day doesn't need it ([spark-time-type](../engines/spark/facts/spark-time-type.json), [#2540](https://github.com/AlexanderNenninger/substrait-lean/issues/2540)).

### Spark runs window aggregates without an ORDER BY, and the variance over a frame

Spark runs an aggregate over a whole partition with no ORDER BY (`SUM(x) OVER (PARTITION BY k)`), and `VAR_*` and `STDDEV_*` over a window, as DuckDB does. Snowflake runs the first too. Ranking and offset functions still need an ORDER BY there ([#2540](https://github.com/AlexanderNenninger/substrait-lean/issues/2540)).

### Integer `SUM`s are proved with checks under Polars's profile

`verify(semantics="polars")` now proves a plan whose only possible issue is an assumed one, such as an integer `SUM` that may leave 64 bits, where the plan leaves no choice of rows. Polars wraps where the reference raises, but the job checks the assumed issues on the data before it uses the result, and on data that passes the check the two agree. `Report.meaning.with_checks` marks that verdict, which is PROVED_WITH_CHECKS as on the portable route, and the basis reads `unreached: issue (assumed, checked on the data)` ([#2545](https://github.com/AlexanderNenninger/substrait-lean/issues/2545)).

### `verify(semantics="polars")` and `"spark"` give the verdict under the engine's own profile (breaking: `ProfilePendingWarning`)

A report under an engine's semantics now holds `Report.meaning` (`sverify.types.Meaning`): whether the postconditions hold under that engine's own profile, the reason each option where the profile allows more than the portable semantics does not change that, and the options with no reason, which leave it unproved. The rest of the report, and every run, rest on the portable route, as before. `sverify.errors.ProfilePendingWarning` is gone: `verify` no longer warns under these semantics, so drop any filter or `except` that names it ([#2545](https://github.com/AlexanderNenninger/substrait-lean/issues/2545)).

### `MIN` and `MAX` without lists are proved under an engine's profile

`verify(semantics="polars")` and `semantics="spark"` now prove a plan that takes `MIN` or `MAX` where no list or struct occurs anywhere in the plan. Where a NULL element sorts in a list matters only when a value is a list, so the option is never reached there, and the report names the basis `no list` (`Report.meaning.bases`). On the Ibis catalogue this proves five more plans on Polars (13 to 18 of 54) and nine more on Spark (31 to 40) ([#2545](https://github.com/AlexanderNenninger/substrait-lean/issues/2545)).

### Polars's profile states its own decimal rescale

A cast of a decimal to a smaller scale rounds half to even on Polars ([polars-decimal-casts](../engines/polars/facts/polars-decimal-casts.json)), and half away from zero in the reference, yet Polars's profile stated the reference's cast, and the generated lowering wrote Polars's native cast as proved. `Profile.polars` now rounds that cast half to even, as its table states, and the lowering writes the reference's value from Polars's truncation, as the `decimal_round_half_away` shim does. A check over each engine's tables keeps every native entry's options at the reference's behaviour ([#2566](https://github.com/AlexanderNenninger/substrait-lean/issues/2566)). The values sverify writes and runs are unchanged: Polars's run path already shimmed the cast.

### DuckDB's decimal-to-integer cast comes from the proved lowering

DuckDB's `CAST` of a decimal to an integer rounds half away from zero, and the
reference truncates. Sverify's DuckDB SQL writes `CAST(trunc(x) AS BIGINT)` as
before, but it now comes from a template the Lean build proves gives the
reference's value at every scale (`Lowering.dtrunc_agree`), so the cast leaves
DuckDB's list of unproved natives, which is now empty. A decimal narrowed to a
smaller integer checks its range on the 128-bit value (`HUGEINT`) before the
cast ([#2572](https://github.com/AlexanderNenninger/substrait-lean/issues/2572)).

### DuckDB's float-to-integer casts come from the proved lowering

DuckDB's `CAST(x AS BIGINT)` of a double rounds halves to even, and the
reference truncates. Sverify's DuckDB SQL now truncates first
(`CAST(CASE WHEN x < 0 THEN CEIL(x) ELSE FLOOR(x) END AS BIGINT)`, and the
same under `TRY_CAST`), from a template the Lean build proves gives the
reference's value (`Lowering.ftoi_agree`, `Lowering.ftoiOrNull_agree`). The
profile states DuckDB's rounding cast, so the two functions leave DuckDB's
list of unproved natives (#2572).

### Concatenation is proved on DuckDB, Polars and Spark

String concatenation (`||`, `concat`, `lpad`'s padding, dbt's surrogate keys) now
has proved evidence on every engine where it was tested: each engine's table
states the NULL-propagating form its writer emits (`ACCEPT_NULLS`), from its
facts, and the generated lowering's proof covers it
([#2572](https://github.com/AlexanderNenninger/substrait-lean/issues/2572), ruling 282).

### A rank over a double sum is refused where the sum is inexact

A rank, top-n or partition over a double `SUM` or `AVG` was proved on Polars and Spark and tested on DuckDB, although an engine that adds in another order ranks two near-equal sums the other way round. The checker's error bound now names every double output column, with no bound where it cannot bound one, and a window's partition and sort keys count as row decisions. Such a plan is refused where the sum is inexact, and runs as before with integer amounts ([#2573](https://github.com/AlexanderNenninger/substrait-lean/issues/2573)). This fixes [0.9.0's known issue](CHANGELOG.md#090-2026-11-24).

### Migration notes for 0.9.0, and old spellings that name their replacement

[docs/upgrading.md](upgrading.md), on the docs site beside the stability page, gives each breaking change of 0.9.0 a migration note with an example, and names the engine fact or upstream record behind each of its soundness fixes ([#2577](https://github.com/AlexanderNenninger/substrait-lean/issues/2577)). More old spellings say what replaced them: a renamed name of `sverify`, `sverify.types`, `sverify.errors`, `sverify.odcs` or `sverify.io` read as an attribute (`sverify.types.Observation` says `sverify.types.Lenses`; `from sverify.types import Observation` still fails with Python's own `ImportError`), `--output-format` and `--json` (`--format`), and `sv.sql(as_=)` (`name=`). A sink class that sets 0.8's `_keeps_retired` is refused with `keeps_retired = True`, and a build with `SVERIFY_PREBUILT_CHECK` set stops naming `SVERIFY_PREBUILT_CHECKER`; both were ignored without a word. `tests/test_breaking_0_9.py` runs each 0.8 spelling.

### Polars's product of decimals comes from the proved lowering

On Polars, sverify now writes the product of two decimals from a template that
the Lean build proves (`Polars.dmulTemplate`, `Polars.dmul_bound`) instead of a
hand-written helper. The template multiplies the unscaled values in Polars's
`Int128` only where the product stays below 2¹²⁶, and raises an overflow
everywhere else. That bound sits past 38 digits, so the overflow only comes
earlier than the reference's own. Because the entry can raise, a plan that
multiplies decimals runs on Polars with its checks kept, even when its report
is guard-free. This includes a sum of decimals at two scales, which rescales
by a product. The report records this per engine (`exact_lowering`) (#2586).

### Polars's `round(x, d)` comes from the generated lowering

On Polars, sverify now writes `round(x, d)` from the generated lowering table,
as Polars's own `round(d, mode="half_away_from_zero")` for 0 to 22 digits.
The Lean build checks that entry, and the hand-written translation is gone.
Any other number of digits is refused before the run, as before, and the
message names the supported range (#2586).

### Polars's `<<` and `>>` are proved templates

Polars has no shift. Sverify now writes `<<` and `>>` on Polars from the generated lowering table, in Polars's 64-bit functions, each proved in Lean to give the reference's value on every input (`Polars.bit_shl_agree`, `Polars.bit_shr_agree`), in place of two hand-written helpers ([#2586](https://github.com/AlexanderNenninger/substrait-lean/issues/2586)).

### Polars's `strpos` comes from the proved lowering

On Polars, sverify now writes `strpos` from the generated lowering table, as one
more than the characters before the first match. The characters come from the
first part of `str.split`, through a new internal function, `sverify_split_first`.
The Lean build proves this equals the reference's position at every input,
non-ASCII text included. Polars's `str.find`, which counts bytes from 0, is no
longer called, and the hand-written `strpos_chars` translation is gone. DuckDB
lowers the internal function with `split_part`, and Spark refuses it; no frontend
produces it (#2586).

### Polars's `substring` comes from the proved lowering

On Polars, `substring(s, a, n)` is now a template the Lean build proves gives the
reference's value (`Polars.substrWrap_agree`, `Polars.substrLeft_agree`), written over
Polars's own `str.slice`, which counts code points from 0. A start left of the string
with `negative_start = LEFT_OF_BEGINNING` pads the string and slices twice. The
hand-written position rewrite is gone, and substring runs faster on Polars. A constant
length of `2³²` or more, or more than `2³¹` with `LEFT_OF_BEGINNING`, is refused when the
plan is lowered ([#2586](https://github.com/AlexanderNenninger/substrait-lean/issues/2586)).

### `round(x, d)` gives `0.0` where a negative value rounds to zero

The reference's `round(x, d)` now keeps a zero as it is and gives `0.0` where a
negative value rounds to zero (`round(-0.004, 2)`), as `round(x)` already did.
Before, it gave IEEE's `-0.0`. Both zeros are one class under the default lens,
so this changes results only under `zeros="exact"`. On Polars, and on DuckDB
where `d` is 0 or less or more than 22, `round(x, d)` now comes from a template
the Lean build proves gives the reference's value, `0.0` included; DuckDB's SQL
for it there is shorter, at some cost in speed. At 1 to 22 digits DuckDB runs
`round(x * 10^d) / 10^d` ([#2825](https://github.com/AlexanderNenninger/substrait-lean/issues/2825), [#2586](https://github.com/AlexanderNenninger/substrait-lean/issues/2586)).

### `INTERSECT` after an unparenthesised `UNION` or `EXCEPT` is refused

SQLGlot reads `a UNION ALL b INTERSECT ALL c` left to right, as `(a UNION ALL b) INTERSECT ALL c`, where DuckDB and Spark bind `INTERSECT` first. Sverify's SQL lift read the query as SQLGlot does, so a plan could mean other rows than DuckDB gives for the same text. The lift now refuses the chain and names the parentheses that keep its meaning, `a UNION ALL (b INTERSECT ALL c)` ([upstream/bugs/SG-11.json](upstream/bugs/SG-11.json), found by the replay of Spark's golden files, [#2615](https://github.com/AlexanderNenninger/substrait-lean/issues/2615)).

### The SQL lift refuses a unary `+` in Spark SQL and a semi join's unqualified `USING` key

SQLGlot drops a unary plus, where Spark reads `+ '1'` as the double 1.0, so the Spark SQL lift now refuses a unary `+` ([upstream/bugs/SG-12.json](upstream/bugs/SG-12.json)). SQLGlot's name resolution fails on `LEFT SEMI JOIN … USING (k)` and `LEFT ANTI JOIN … USING (k)` where the query names `k` without its table; the lift refuses those and names the `ON` form instead of failing with SQLGlot's error ([upstream/bugs/SG-13.json](upstream/bugs/SG-13.json)). The replay of Spark's golden files found both ([#2615](https://github.com/AlexanderNenninger/substrait-lean/issues/2615)).

### `from sverify.contracts import unique, Report` raises, as 0.9.0 said

0.9.0's changelog said that `sverify.contracts` re-exports nothing, but 25 public names it imported for its own use (`unique`, `Report`, `Unique`, `Issue`, `Lenses` and others) still imported from it. They are private there now, so such an import raises `ImportError`. Import them from `sverify` and `sverify.types` ([#2622](https://github.com/AlexanderNenninger/substrait-lean/issues/2622)).

### Each engine states what a rerun gives

Every engine option a rerun of a catalogue plan can vary now has a statement in that engine's table: exact, up to a lens (the sign of zero, the plan's float bound), or open, each with its facts. The rerun check reads them, so a route that reads a statement it can't meet is refused, and the refusal names the option and its facts. A Polars degenerate `CORR` (NULL against NaN between runs) is open and refused on a rerun. `MIN` and `MAX` of a column that holds no doubles no longer read the sign of zero. An option with no statement still passes the rerun check until [#2741](https://github.com/AlexanderNenninger/substrait-lean/issues/2741) ([#2628](https://github.com/AlexanderNenninger/substrait-lean/issues/2628)).

### Spark's double-to-integer casts come from the proved lowering

Spark's `CAST` and `TRY_CAST` of the double 2⁶³ to `BIGINT` give 2⁶³ − 1 under
ANSI, where the reference raises or gives NULL. Sverify's Spark SQL now writes
these casts from the generated lowering table. The Lean build proves that its
template matches the reference: it raises (or gives NULL) at 2⁶³ and above, and
at the double just below −2⁶³ and lower, before the cast. The range check that
the Python writer used to do is gone. Every out-of-range value reports
sverify's `badCast` error, never Spark's own (#2630).

### A rerun's tolerance holds between runs

A stated `reproducible=sv.equivalent(floats=sv.within(abs=...))` was met against the plan's bound on each run's distance to the reference, so two runs up to twice that bound apart passed. The checker now meets it against the bound between two runs: twice the absolute bound (`FloatBounds.rerun_abs`), and the relative bound as it is, which already holds between any two runs (`epsilon_sum_rel`). A tolerance between the plan's absolute bound and twice it is refused now, and the refusal's suggested `sv.max_rows` counts the doubled bound. The sinks' default (`floats="plan"`) is unchanged ([#2631](https://github.com/AlexanderNenninger/substrait-lean/issues/2631)).

### An integer literal counts at its own digits in decimal arithmetic

In decimal `+`, `-`, `*` and `%`, an integer literal now counts at its own digits, as DuckDB, Spark and Ibis count it, and any other integer operand still counts as `DECIMAL(19, 0)` (D79). For a `DECIMAL(15, 2)` column `d`, `1 - d` is now `DECIMAL(16, 2)` and `d * (1 - d)` `DECIMAL(32, 4)`, where they were `DECIMAL(22, 2)` and `DECIMAL(38, 4)`. The values are the same.

Recomputes sinks: once, for plans with an integer literal in decimal arithmetic (their plan digest changes); the values are the same. A Delta or Iceberg sink keeps its stored column types: the narrower values cast up into them. A sink created after this change gets the narrower type, and so does a function sink or a `Sink` subclass of your own, which receives the node's types: a column it wrote as `DECIMAL(22, 2)` arrives as `DECIMAL(16, 2)` ([#2643](https://github.com/AlexanderNenninger/substrait-lean/issues/2643)).

### `engines.plan.to_sql` always writes the checks; rewritten SQL names its preconditions

- `sverify.engines.plan.to_sql` no longer takes `guards=` or `unchecked=`. It writes every run-time check, so SQL without them never leaves a run that checks the preconditions on its data. `Report.run` still drops checks where a proof allows it.
- `Report.to_sql(optimize=True)` starts the SQL with a comment naming each precondition the rewrite reads, as `requires` states it. There's no comment where the rewrite reads none ([#2643](https://github.com/AlexanderNenninger/substrait-lean/issues/2643)).

### A decimal `AVG` can run guard-free on Polars

A verified plan with a decimal `AVG` of bounded values can run on Polars without
its per-row checks: the model of Polars now divides the sum by the count before
rescaling it, as Polars does ([#2643](https://github.com/AlexanderNenninger/substrait-lean/issues/2643)).

### Polars runs more decimal products without guards

A plan that multiplies decimals runs on Polars without its guards where the declared types bound the product below 2¹²⁶, the most Polars's 128-bit product holds exactly. Ten of the TPC-H contracts in the catalogue run guard-free on Polars now, among them Q3, Q5, Q6 and Q10 ([#2643](https://github.com/AlexanderNenninger/substrait-lean/issues/2643)). A product whose operands the types do not bound, such as one that reads a decimal `AVG`, keeps its guards.

### Polars keeps a struct's field names

A struct column run on Polars kept its values but came back with fields named
`f0`, `f1`, … in place of the names the plan declares; nested structs were
refused. Polars now returns each struct, nested ones and those inside lists,
with its plan's field names, as the other engines do
([#2646](https://github.com/AlexanderNenninger/substrait-lean/issues/2646)). A
plan's `baseSchema` now also names the fields of a struct inside a list or
map, as Substrait's `NamedStruct` does.

### Split keys and messages name the column after a struct

A table with a struct column before a plain one had its plain columns read
from the struct's field names. `run_sharded`'s `keys` and `unique` then
pointed at the wrong column, and messages named a struct field in
place of the column. Both now read a table's top-level column names
([#2661](https://github.com/AlexanderNenninger/substrait-lean/issues/2661)).

### SQL: IS beside a comparison is refused without parentheses

`sv.sql` refused nothing where SQLGlot and the engine group an `IS` predicate differently: `c = c IS NULL` is `(c = c) IS NULL` to DuckDB and Spark, and the lift read `c = (c IS NULL)`, so a verified plan could compute other rows than the query. The lift now refuses an unparenthesised `IS [NOT] NULL`, `IS [NOT] TRUE`/`FALSE` or `IS [NOT] DISTINCT FROM` beside a comparison, and in Spark's SQL `IN`, `BETWEEN`, `LIKE`, `ILIKE` and `RLIKE` too. Parentheses say which reading is meant ([#2663](https://github.com/AlexanderNenninger/substrait-lean/issues/2663)).

### DuckDB: an integer or decimal equal to a decimal of a higher scale is NULL for a NULL operand

On DuckDB, sverify wrote `a = 1.5` for a BIGINT or INT `a` (and any equality across decimal scales) so that it gave `false` for a NULL `a`, where the plan states NULL. A verified `a <> 1.5`, or `NOT (a = 1.5)`, kept the rows where `a` is NULL. The comparison is now NULL there, and its SQL is about half as long ([#2664](https://github.com/AlexanderNenninger/substrait-lean/issues/2664)).

### DuckDB: decimals of scale 20 or more compare and average without an overflow

On DuckDB, comparing decimals of different scales, or an integer with a decimal, and a decimal `AVG` raised an overflow whenever one side had a scale of 20 or more (`DECIMAL(38, 20)` against `DECIMAL(38, 2)`), where the plan states a value. Sverify now writes the decimal's unscaled integer in two parts that each fit 38 digits, at every scale ([#2668](https://github.com/AlexanderNenninger/substrait-lean/issues/2668)).

### Polars: a decimal constant of more than 28 digits keeps every digit

On Polars, a plan's decimal literal with more than 28 significant digits ran with a rounded value, and one of 38 digits could come out NULL, where the plan and DuckDB keep it exact. The same path reads an input inlined into the plan. Polars now reads the literal exactly ([#2673](https://github.com/AlexanderNenninger/substrait-lean/issues/2673)).

### `date_trunc` of a date cast to a timestamp is a timestamp

A plan with `date_trunc(unit, CAST(d AS TIMESTAMP))` over a DATE `d` was read as the date's truncation: it gave a DATE where the plan states a TIMESTAMP, and refused the units below a day. It now truncates the timestamp, for every unit, as DuckDB does ([#2675](https://github.com/AlexanderNenninger/substrait-lean/issues/2675)).

### Polars: a decimal modulus of NULL by zero is NULL

On Polars, `d % n` of a decimal raised a division by zero on a row where `d` is NULL and `n` is 0, where the plan states NULL. It now gives NULL there, as DuckDB does, and still raises for a value over zero ([#2677](https://github.com/AlexanderNenninger/substrait-lean/issues/2677)).

### Stars after a `USING` or `NATURAL` join are refused where SQLGlot loses columns

SQLGlot expands `a.*, b.*` over a `NATURAL JOIN`, and `*` over a `USING` or `NATURAL` join followed by another join, to fewer columns than DuckDB and Spark give: it drops the second key column. Sverify's SQL lift read the query as SQLGlot does, so its plan had other columns than the engine's result. The lift now refuses these stars and asks for the column list ([upstream/bugs/SG-15.json](upstream/bugs/SG-15.json), [#2679](https://github.com/AlexanderNenninger/substrait-lean/issues/2679)).

### Ibis: a decimal constant of more than 28 digits in `coalesce`, `case` or `isin`

Writing an Ibis expression that brings a decimal constant of more than 28 digits to a column's scale (`fill_null`, `ibis.cases`, `isin`) raised `decimal.InvalidOperation`. It now writes the constant at the column's scale exactly ([#2680](https://github.com/AlexanderNenninger/substrait-lean/issues/2680)).

### Spark's `round` of `-0.0` is stated

Spark's `ROUND`, `BROUND` and `ROUND(x, d)` give `0.0` for the input `-0.0`, where the reference keeps `-0.0`. The two zeros are one class the reference leaves open (`round_zero_sign`), so Spark's value is within the class and sverify's results do not change: Spark's own function is now written beside its profile and proved equal to it up to the zero's sign, and [the trusted base](trusted-base.md) lists it in a table of its own ([#2685](https://github.com/AlexanderNenninger/substrait-lean/issues/2685)).

### Ibis: `find_in_set` of NULL is NULL

`s.find_in_set(values)` gave -1 for a NULL `s`, as Ibis's DataFusion SQL does, where Ibis on DuckDB gives NULL. A verified filter on `find_in_set(...) == -1` kept the NULL rows Ibis drops. It now gives NULL there, and a NULL among the values no longer matches ([#2688](https://github.com/AlexanderNenninger/substrait-lean/issues/2688)).

### Ibis: a rounded decimal constant in `fill_null`, `coalesce` or `ifelse` is refused with a reason

`floor`, `ceil` and `round` of a decimal constant have no precision in Ibis. As a branch of `fill_null`, `coalesce`, `ifelse` or `cases`, they made sverify raise a `TypeError`. The step is now refused with a message that says to cast the value to `DECIMAL(p, s)` ([#2691](https://github.com/AlexanderNenninger/substrait-lean/issues/2691)).

### A decimal CASE has its widest branch's digits

The checker typed a `CASE` (an Ibis `ifelse`, `cases` or `coalesce`) by its first branch. When the branches were decimals of one scale with other integer digits, a `SUM` or `+` of the `CASE` got a precision too small for the wider branch. It raised an overflow where Ibis on DuckDB gives the value. The `CASE` now has the widest branch's digits ([#2693](https://github.com/AlexanderNenninger/substrait-lean/issues/2693)).

### The engine report names calls that are any value under the engine's profile

Under `semantics="<engine>"`, where the engine's model allows any value at every call of a function group (ruling 295 W), `Report.meaning`'s line now adds that the call is proved for the lowered run and is any value under the engine's own profile ([#2697](https://github.com/AlexanderNenninger/substrait-lean/issues/2697)).

### Ibis: `isnan()` of NULL is NULL

An Ibis expression now means what Ibis on DuckDB computes for it wherever the reference gives a value ([D74](decisions.md#d74-the-ibis-frontend-refines-ibis-on-duckdb)). This breaks one idiom. `isnan()` of NULL was FALSE and is now NULL, in plans and in contracts. A filter on `~x.isnan()` drops the rows where `x` is NULL, which it used to keep, and a `requires` or `ensures` of `~_.v.isnan()` now asks for a non-NULL `v` as well. On a column that may be NULL, write `(~_.v.isnan()).fill_null(True)`, which `verify` names when it can't prove the plain one. Where the column is NOT NULL, `~_.v.isnan()` stays as it is. A stored sink of a pipeline recomputes on its next refresh, which names D74 as the reason ([#2702](https://github.com/AlexanderNenninger/substrait-lean/issues/2702)).

### The checker process is safe across `fork` and a rebuild in place

A process forked from one that has used sverify (`multiprocessing` with the `fork` start method, the default on Linux up to Python 3.13) starts its own `substrait-check` process, where it used to share its parent's pipes and could read the parent's answers. A child's exit no longer stops its parent's checker. A checker rebuilt in place while a Python process runs gets a new process and no answers remembered from the old build ([#2732](https://github.com/AlexanderNenninger/substrait-lean/issues/2732)).

### `to_substrait` makes each double operation canonical once

`Report.to_substrait()` wrote ST-4's canonical form (`if is_nan(y) then NaN else y`, with `y = x + 0.0`) seven times around each double operation of a plan with shims, where once gives the same values: an exported `x * 1.5` was 7,585 bytes of relations, and is 1,725 now ([#2743](https://github.com/AlexanderNenninger/substrait-lean/issues/2743)).

### Incremental views leave the row order open where the observation does

An incremental view's plans now run without the numbering that keeps the reference's row order, under every lens whose `rows` isn't `"sequence"`, as `Report.run` now does: its first run, its delta plans and its recomputations. Its state is a bag, so its rows are the same. A view whose plan has a `LIMIT` or a window over ties keeps the numbering unless its report is deterministic; [#2795](https://github.com/AlexanderNenninger/substrait-lean/issues/2795) tracks lifting that. On the laptop at 10⁶ rows a Polars join view builds 2.4× faster and a DuckDB window view 1.8× faster (`docs/optimizations.md`, "The row ordinal"; [#2759](https://github.com/AlexanderNenninger/substrait-lean/issues/2759)).

### Deeper plans run

`Report.run` raised `RecursionError` on a plan nested more than about 500 levels deep, such as Ibis's `describe()` of a table with over a hundred columns: the check of the plan's sort keys walked it one Python frame per level. That walk, and the one that lists the tables a plan reads, now keep their own stack ([#2760](https://github.com/AlexanderNenninger/substrait-lean/issues/2760)).

### Polars: a comparison with NULL no longer raises on the streaming engine

Sverify now writes a comparison whose operand is NULL on every row as a NULL
literal on Polars. Polars rewrote `x == NULL` into a form its streaming engine
rejects with 2 to 4 threads (`ShapeError: zip node received non-equal length
inputs`), so such a plan could fail on small machines
([#2761](https://github.com/AlexanderNenninger/substrait-lean/issues/2761),
[upstream/bugs/PL-24.json](upstream/bugs/PL-24.json)).

### A typed NULL keeps its type above two projections

`CAST(NULL AS DOUBLE)` projected beside a sum of two nested calls, such as
`(- d) + (d + d)`, was still written as an `i64` NULL, so Polars returned an
`int64` column and DuckDB an untyped one. The written plan now keeps the
declared type there too
([#2764](https://github.com/AlexanderNenninger/substrait-lean/issues/2764)).

### Wide tables run with assumed preconditions

The check a run makes of its assumed preconditions joined one row per check in a chain, one level per check, and a table of a few hundred columns (Ibis's `describe` of 400 columns has about 800 checks) overflowed Python's recursion limit in the writers. The checker now joins them as a balanced tree, as deep as the logarithm of their number, with the same row in the same column order ([#2769](https://github.com/AlexanderNenninger/substrait-lean/issues/2769)).

### Wide unions run

A chain of `UNION ALL`s, as `a.union(b).union(c)` builds it, ran into Python's recursion limit after a few hundred inputs, in the Ibis front end and in each engine's writer. Sverify now reads and writes such a chain as one union of its inputs, and a union of 1,000 inputs verifies and runs on DuckDB, Polars and Spark. The other walks over a plan's JSON keep their own stack too. The writers still recurse once per level of nested relations, so a plan more than about 400 relations deep raises `RecursionError` before it runs ([engines](engines.md#what-each-engine-does), [#2769](https://github.com/AlexanderNenninger/substrait-lean/issues/2769)).

### `sverify check` takes several targets

`sverify check a.py b.py` checks each target in turn and exits with the worst code ([#2772](https://github.com/AlexanderNenninger/substrait-lean/issues/2772)). Among several, a `.py` file with no contracted transform is skipped with a note and exit 0, so a glob or a pre-commit hook can pass every module; a single such file still exits 2 ([#2773](https://github.com/AlexanderNenninger/substrait-lean/issues/2773)). With `--format json` each target's document is one line (JSON Lines), and `--format sarif` writes one run for all of them. `--fix`, `--diff` and `--against-sink` take one target.

### A tied-down pick reruns under `zeros="exact"`

A plan determined exactly is now determined up to the class too: a `MIN`, `MAX` or `QUANTILE_DISC` with the suggested tie-down above it reports `deterministic`, names no class place, and reruns under `zeros="exact"` on every engine.

### A `CASE` that fixes a picked double makes the plan exact

A plan that picks a double (`MIN`, `MAX`, `QUANTILE_DISC`, a `GROUP BY` or `DISTINCT` key) leaves open which zero and which NaN it returns. A projection above the pick that fixes the member, `CASE WHEN c = 0.0 THEN 0.0 WHEN isnan(c) THEN CAST('NaN' AS DOUBLE) ELSE c END`, with the bare pick left out of the output, now makes the plan determined exactly, and the report suggests that projection at each pick. The dependency report (`--transfer`, the rerun check) no longer lists the pick's zero sign above it. A rerun under `zeros="exact"` of such a plan reruns on every engine (#2862) ([#2785](https://github.com/AlexanderNenninger/substrait-lean/issues/2785)).

### A tie-down below a join fixes the zero's sign

A tie-down of a picked double, `CASE WHEN m = 0.0 THEN 0.0 WHEN isnan(m) THEN CAST('NaN' AS DOUBLE) ELSE m END`, is now recognised through cross products and through inner, left, semi and anti joins whose condition no open member can change, as with a join on integer or string keys. A plan that ties a `MIN`, `MAX` or key down in a CTE and joins it then reports `deterministic` exactly and reruns under `sv.equivalent(zeros="exact")`. A tie-down below an aggregate, a window or an unnest, or over a computed value, is recognised later ([#2949](https://github.com/AlexanderNenninger/substrait-lean/issues/2949)); above them it is recognised already ([#2785](https://github.com/AlexanderNenninger/substrait-lean/issues/2785)).

### `atan2` of a zero and a non-positive `x` raises

`atan2(y, x)` now raises a domain error where `y` is `0.0` or `-0.0` and `x` is zero or negative:
there the result, `±π` or `±0`, depends on which zero `y` is
([D76](decisions.md#d76-the-reference-raises-where-a-zeros-member-decides-the-result),
[#2787](https://github.com/AlexanderNenninger/substrait-lean/issues/2787)). `verify` infers the
precondition, and the SQL sverify writes raises on such a row. Under `semantics="duckdb"` and the
other engines' semantics the engine's own value stays.

### IEEE division by a zero raises under every semantics

A double divided by a zero now raises under `semantics="duckdb"` too, as it does under the
default semantics: its `±inf` would tell `0.0` from `-0.0`
([D76](decisions.md#d76-the-reference-raises-where-a-zeros-member-decides-the-result),
[#2787](https://github.com/AlexanderNenninger/substrait-lean/issues/2787)). DuckDB SQL `x / y` of
doubles therefore needs `y != 0.0`, stated in `requires` or ruled out by `NULLIF(y, 0)` or a
filter. `inf / inf` stays NaN under DuckDB's semantics.

### A margin check over a `LIMIT` with ties shares its input with the run

A run whose margin check sums over a `LIMIT` or a window over ties no longer numbers the rows for the check's sake when the check sums an aggregate's input. That input runs once into a table, and the check and the run read it, so they read one choice of tied rows. The run then keeps every check of its expressions. `Rel.allowed_substRead` proves the result one the plan allows. On the laptop at 10⁶ rows such a run takes 1.3–1.7× less time on DuckDB and 4.7–9.7× less on Polars (`docs/optimizations.md`, "The row ordinal"). A window's margin check keeps the numbering ([#2792](https://github.com/AlexanderNenninger/substrait-lean/issues/2792)).

### Rounding runs as the engines' own `ROUND` and `CEIL`

`round`, `round_even`, `ceil` and `round(x, d)` of a double now give IEEE's `-0.0` for a negative
value that rounds to zero in the model, as DuckDB and Polars do
([D75](decisions.md#d75-the-reference-keeps-ieees-zero-under-rounding),
[#2796](https://github.com/AlexanderNenninger/substrait-lean/issues/2796)). The SQL sverify writes
for DuckDB and the Polars run call the engines' own functions, with no `CASE` around them. Results
change only in a zero's sign, which `round_zero_sign` leaves open: stored sinks are not
recomputed.

### The DuckDB SQL lift reads a zero's sign as DuckDB does

A bare `-0.0` beside a `DOUBLE` (`CASE WHEN x > 0 THEN -0.0 ELSE x END`, `x * -0.0`) is a
`DECIMAL`, whose one zero DuckDB casts to `+0.0`; the lift gave `-0.0`. A negated constant
double (`-0.0::DOUBLE`) is IEEE's `-0.0`; the checker folded it to `+0.0`. Both now match
DuckDB, which matters where an observation reads a zero's sign (`zeros="exact"`)
([#2799](https://github.com/AlexanderNenninger/substrait-lean/issues/2799)).

### Polars runs nested decimal products in linear-size plans

On Polars, a decimal product whose operand is itself a product now reads that operand as a column of its own. Before, the operand's whole expression was copied into each place the product's guarded form reads it, so the plan grew with each level of nesting. For TPC-H Q1, `SUM(l_extendedprice * (1 - l_discount) * (1 + l_tax))`, the plan's longest line goes from 384,642 characters to 2,808. Polars can describe the plan again: past 65,535 characters its formatter panics (PL-20), and sverify had reported the plan as uninspectable. The query also runs about 15 times faster on 20,000 rows. Results are the same ([#2801](https://github.com/AlexanderNenninger/substrait-lean/issues/2801)).

### Verifying a wide table is 2.5 times faster

The checker parsed a contract request again for each of its analyses. It now parses it once. For Ibis's `describe()` of a 400-column table, the check takes 20 s, down from 51 s, and peaks at 0.58 GB instead of 0.76 GB. The report is the same ([#2821](https://github.com/AlexanderNenninger/substrait-lean/issues/2821)).

### The written SQL carries only the columns it reads

The SQL sverify writes for DuckDB, Spark and Snowflake listed every column of a table at every step above it, so its size grew with the table's width times the plan's steps. It now writes only the columns something above reads. The check of a wide table's assumed preconditions shrinks most: for Ibis's `describe()` of 400 columns the check's SQL is 2.2 MB, and the run peaks at 2.3 GB, where before it ran out of an 8 GB cap ([#2821](https://github.com/AlexanderNenninger/substrait-lean/issues/2821)).

### `FIRST` and `LAST` keep NULLs on DuckDB, Polars and Spark, as their profiles now say

The engine profiles state what each engine's `first` and `last` do with a NULL among their values: they keep it, where sverify's reference skips it ([D78](decisions.md#d78-a-null-among-an-aggregates-values-agg_nulls), [#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824)). Under `semantics="duckdb"` (or Polars, Spark) such a value is open where the group holds a NULL. On Polars the plan sverify runs skips the NULLs itself, proved; DuckDB's and Spark's SQL skip them as before, and their reports name that step until their writers take the same plan ([#2902](https://github.com/AlexanderNenninger/substrait-lean/issues/2902)). No result changes.

### Named renderings, and a faster decimal-to-double cast on Spark

- The lowering coverage now labels as `rendered` each function of DuckDB,
  Spark and Polars that is written as a fixed composition of the engine's
  own, and [the trusted base](trusted-base.md#renderings) lists each with its
  fact and its test
  ([#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824)).
- Spark SQL casts a decimal to a double with its own `CAST`, no longer
  through the decimal's text, which was about three times slower.

### `round(x, d)` on DuckDB 2.0.1 gives the reference's value at a midpoint

At 1 to 22 digits, DuckDB 2.0.1's own `round(x, d)` lets the exact product decide a
midpoint: `round(2.675, 2)` is `2.67` there, where the reference gives `2.68`
([duckdb-round-digits-3](../engines/duckdb/facts/duckdb-round-digits-3.json),
[#2825](https://github.com/AlexanderNenninger/substrait-lean/issues/2825)). Sverify's
DuckDB SQL now writes `round(x * 10^d) / 10^d` at those digits, as its Spark SQL does,
so a verified plan gives the reference's value on DuckDB 2.0.0 and 2.0.1 alike.
`verify(..., semantics="duckdb")` refuses `round(x, d)` of a double at those digits,
since the DuckDB profile states 2.0.0's value there; verify under the default semantics to run it.

### DuckDB 2.0.1's facts are probed on 2.0.1

DuckDB 2.0.1 is one of the versions `semantics="duckdb"` was probed at, as in 0.9.0, so a run on it gives no `EngineVersionWarning`. The arithmetic, cast and aggregate facts that held only 2.0.0's evidence now hold 2.0.1's too: 23 replayed as recorded and 9 probed afresh ([#2827](https://github.com/AlexanderNenninger/substrait-lean/issues/2827)). DuckDB 2.0.1's own `fsum` and `favg` use Neumaier's summation (`duckdb-fsum-infinity`). Sverify writes neither, so no plan's result changes.

### `strftime` of a NULL timestamp is NULL for every format

On DuckDB and Spark, `strftime(ts, fmt)` with a format that reads no part of the timestamp (`'%%'`, plain text, or `''`) gave the format's text for a NULL `ts`. It is now NULL, as the reference has it and as Polars gave it, and so is the SQL sverify writes for Snowflake ([#2837](https://github.com/AlexanderNenninger/substrait-lean/issues/2837)).

### A decimal quotient runs on DuckDB at every scale it verifies, and a wide divisor is refused

A decimal divided by an integer (`sverify_decimal_div`) no longer overflows a HUGEINT on DuckDB at a step of 19 decimal places, and runs at result scale 38. On DuckDB a step of more than 19 places is refused with a reason. In the SQL sverify writes for every engine, a decimal divisor of more than 18 digits is refused, with the hint to cast the divisor to `BIGINT` or to 18 digits ([#2844](https://github.com/AlexanderNenninger/substrait-lean/issues/2844)).

### Polars raises on non-ASCII text where engines differ

Polars now raises where the reference and DuckDB raise: `ascii`, `reverse`, a regular expression with `\d`, `\w`, `\s` or `\b`, and `ILIKE` of text that is not ASCII, and `upper` or `lower` of a character the engines map differently ([#2857](https://github.com/AlexanderNenninger/substrait-lean/issues/2857)). Before, it returned its own value. A plan whose text is declared ASCII has these checks proved away.

### DuckDB's integer `AVG` is proved

An `AVG` declared to give an integer is written on DuckDB as the exact sum truncated by the count, `CAST(SUM(v) // COUNT(v) AS BIGINT)` over a HUGEINT sum, as before. The report now lists that rendering as proved, by `Shim.avg_trunc` on the fact [`duckdb-avg-int-rendering`](../engines/duckdb/facts/duckdb-avg-int-rendering.json). A differential test checks it at every integer width, past 2⁶³ ([#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824)).

### Polars 2.2 is the supported Polars

`sverify[polars]` now requires `polars>=2.2.0,<2.3`, and Polars 2.1 is refused as out of range (D70). Every Polars fact was probed again on 2.2.0 ([#2900](https://github.com/AlexanderNenninger/substrait-lean/issues/2900)), and `Profile.polars` states what 2.2.0 computes:

- `str.find` counts characters from 0 ([polars-strpos-2](../engines/polars/facts/polars-strpos-2.json)). The translation writes `strpos` from the split as before, so results don't change. `ZERO_BASED_BYTES`, which only Polars 2.1 gave, leaves the `string_positions` option.
- `min` and `max` of lists and structs run on 2.2, with a NULL element lowest ([polars-list-order-2](../engines/polars/facts/polars-list-order-2.json)). Polars's profile states `LEAST` where it left the option open. The portable route still refuses them on Polars where a NULL element can decide.
- `var` and `std` of a NaN or an infinity are NaN on every path, the one-row streaming `group_by` included ([polars-var-pop-one-nan-2](../engines/polars/facts/polars-var-pop-one-nan-2.json), PL-14). The translation no longer writes its NaN guard there.

### First, last and lists on DuckDB and Spark rest on a proof

DuckDB's and Spark's `first` and `last`, and DuckDB's `list`, keep a NULL among a group's values, where sverify's reference skips it. The SQL writers used to drop those NULLs themselves. They now write the reference's own filter as the aggregate's `FILTER (WHERE …)`. Spark's `first` and `last`, and DuckDB's `list`, are proved routes now and no longer cite [#2902](https://github.com/AlexanderNenninger/substrait-lean/issues/2902). DuckDB's `first` and `last` stay tracked there, since a window can't carry the filter.

### Deep plans check faster

Sverify checks a deeply nested plan in time close to linear in its depth: the
checker works out each relation's column kinds once, and looks up a
projection's declared kinds only in a plan that declares some. A filter nested
80 `AND`/`OR` levels deep took over eight minutes to check
([#2904](https://github.com/AlexanderNenninger/substrait-lean/issues/2904)).

### A pipeline holds a Delta or Iceberg version as files only where its engine reads them

Whether a pipeline holds a Delta or Iceberg source as its version's files, or keeps a copy of the rows, now depends on whether the engine its views run on can read those files. Before, it depended on the connection's engine. A Spark session that doesn't share the driver's filesystem (Spark Connect, a cluster) now gets the stored copy instead of files it refuses, and the report says why. A pipeline built with `engine="spark"` on a local session keeps no copy ([#2907](https://github.com/AlexanderNenninger/substrait-lean/issues/2907)).

### The check action and the image move under `distribution/`

The `sverify check` action is now `AlexanderNenninger/substrait-lean/distribution/github-action@<tag>`, and the image's Dockerfile is `distribution/docker/Dockerfile`; releases before this one keep `actions/check` and `docker/` at their own tag. [distribution/README.md](../distribution/README.md) lists every channel sverify ships through ([#2913](https://github.com/AlexanderNenninger/substrait-lean/issues/2913)).

### The tour, the templates and the project's records live under `docs/`

The tour's notebooks are in `docs/notebooks/`, the pipeline, orchestrator and engine templates in `docs/templates/` (the engine template, `SubstraitCheckExamples/DummyEngine.lean`, keeps its module name), the decision ledger in `docs/decisions/`, the upstream bugs in `docs/upstream/`, and this changelog in `docs/CHANGELOG.md`, with its fragments in `docs/changelog.d/` ([#2914](https://github.com/AlexanderNenninger/substrait-lean/issues/2914)). The molab links still open the released notebooks from the `published` branch's `notebooks/`. A link to one of these files at `main` moves with it; a link at a release tag keeps working.

### Development SQLGlot updated to 30.35

The development and CI environment now uses SQLGlot 30.35 (up from 30.22),
matching fakesnow 0.13's requirement. The user-facing cap (`sqlglot<30.18`)
stays until the ibis-project/ibis#12104 fix ships in an ibis-framework release
(not in 12.0.0). Once it ships, a follow-up will unify the user and dev ranges
(#2955).

### Engine template as an outside package

The engine template has a package around it,
[`templates/engine/outside/`](templates/engine/outside/): a lakefile that
requires substrait-lean by git and a `Main.lean` that builds a checker over
the built-in engines and the template's. A workflow builds it outside the
workspace on pushes to `main` that change a Lean input, weekly and by hand, so
an engine from outside can copy a package that builds
([Engine profiles from outside](engine-profiles.md#engine-profiles-from-outside), #2978).

### A continuous quantile of `-inf` and NaN is NaN on Spark and Polars

`median()` and `quantile(q)` of a group whose neighbours of `(n − 1)·q` are `-inf` and NaN now give NaN on Spark and Polars, as on DuckDB. They gave `-inf`, which the reference also allows, so no verdict changes ([#2983](https://github.com/AlexanderNenninger/substrait-lean/issues/2983)).

### Polars and Spark refuse sorts on list keys

A sort on a key that holds a list could return other rows on Polars and Spark
than the reference, while the report said `exact`
([#3004](https://github.com/AlexanderNenninger/substrait-lean/issues/3004)): both
engines order a NULL element lowest
([Polars](../engines/polars/facts/polars-list-order-2.json),
[Spark](../engines/spark/facts/spark-list-order.json)), the reference greatest.
This covers `ORDER BY`, a window's order and an ordered `first`, `last` or
`array_agg`. Their writers now refuse such a key, and under `semantics="polars"`,
`"spark"` or `"substrait"` the report no longer calls the plan proved. DuckDB runs it as before.

### DuckDB SQL: TIMESTAMP - TIMESTAMP verifies

The SQL lift reads `TIMESTAMP - TIMESTAMP` as an interval, as the Ibis producer reads a
timestamp delta, so sessionization's `ts - lag(ts) OVER (...) > INTERVAL 30 MINUTE` verifies,
and so does a timestamp plus or minus such a difference
([#342](https://github.com/AlexanderNenninger/substrait-lean/issues/342)). An INTERVAL output
column is still refused.

### The check action takes a dbt project

A target of `distribution/github-action` that is a dbt project's directory is compiled and checked by sverify-dbt: its findings join the SARIF uploaded to code scanning, and the job summary lists the proved tests that `dbt build --exclude selector:sverify_proved` skips. New inputs `dbt-adapter`, `dbt-profiles-dir` and `selectors`, and outputs `proved-tests` and `selectors-file` ([how-to](how-to-command-line.md#in-github-actions), [#770](https://github.com/AlexanderNenninger/substrait-lean/issues/770)).

Fixes:

- The action's merged SARIF pointed a result's `ruleIndex` at its own log's rules; it points into the merged list now.

### A Dockerfile for a sverify image

`distribution/docker/Dockerfile` builds an image with sverify and the `delta`, `iceberg` and `duckdb` extras on a slim Python, for CI and in-cloud refresh jobs; the Wheels workflow builds and checks it on each run that builds wheels, and no registry publishes it yet ([how-to](how-to-install.md#container-image), [#770](https://github.com/AlexanderNenninger/substrait-lean/issues/770)).

### jaffle_shop in CI

[`dbt/examples/jaffle_shop_ci`](../dbt/examples/jaffle_shop_ci/README.md) runs the check action on jaffle_shop: sverify-dbt proves 16 of its 36 tests, uploads its findings as SARIF and lists the proved tests that `dbt build --exclude selector:sverify_proved` skips ([#770](https://github.com/AlexanderNenninger/substrait-lean/issues/770)). The measurement page gets the measured run without the range stopgap: 16 of 36 tests proved, 14 of the project's own 20 ([dbt-measurements](dbt-measurements.md#jaffle_shop-with-source-assumptions)).

### A pre-commit hook

`sverify-check` runs one `sverify check` on the pipeline files a commit changes, with the sverify installed where pre-commit runs ([how-to](how-to-command-line.md#in-pre-commit), [#770](https://github.com/AlexanderNenninger/substrait-lean/issues/770)). It needs sverify 0.10.0 or later and pre-commit 4.4 or later.

### The check action needs sverify 0.10.0

`distribution/github-action` passes its targets to one `sverify check`, so it needs sverify 0.10.0 or later; with an older `version` it fails once, naming the minimum. Releases before 0.10.0 take the action at their own tag.

### The dbt replay runs dbt-core's sources tests

The dbt replay gives dbt-core's functional tests the environment variable and
`--vars` their fixtures set, so dbt-core's ledger now proves 34 tests (was 22)
and reads 34 input tests (was 3), none unsound. A project dbt itself refuses is
listed under `unextracted` with dbt's own error, without its temporary path,
and the adapter suite's ledger names its release commit
([#859](https://github.com/AlexanderNenninger/substrait-lean/issues/859)).

### Spark SQL reads CAST(DOUBLE AS BIGINT), sum and avg

`sverify_spark`'s SQL front end reads `CAST` of a `DOUBLE` to `BIGINT`, `sum` of a `DOUBLE`, and `avg` of a `DOUBLE` or an integer, each through an entry of Spark's generated lift table proved in Lean to give what `Profile.spark` computes ([#866](https://github.com/AlexanderNenninger/substrait-lean/issues/866)). `CAST` is read as ANSI mode's, which raises out of range; a written `TRY_CAST` stays refused. The double `2⁶³`, where Spark saturates and the reference raises, is left out of the lifted cast. `sum` of an integer stays refused: a partial sum of `BIGINT`s raises in Spark ([spark-sum-int](../engines/spark/facts/spark-sum-int.json)).

### Spark SQL reads double arithmetic

`sverify_spark`'s SQL front end reads `+`, `-`, `*`, `/` and `%` of `DOUBLE`s and `/` of integers, with Spark's semantics. Each lifts to an entry of Spark's generated lift table, proved in Lean to give what `Profile.spark` computes: NaN, the infinities and the sign of zero included ([#866](https://github.com/AlexanderNenninger/substrait-lean/issues/866)). An integer beside a double widens to the double, as Spark does by type precedence.

A double is read in arithmetic, as a column and as a literal (`1e0`). Comparisons of doubles and doubles as keys (`GROUP BY`, `DISTINCT`, set operations), `CASE`, negation, the aggregates other than `count`, the elementary functions, `power` and the casts are still refused, naming #866. Under `semantics="portable"` the generated constructs are refused: their entries are proved for Spark's semantics only.

Spark SQL now also refuses `a = b < c` and `a <> b < c`, which Spark reads left to right and SQLGlot as `a = (b < c)` (SG-18).

### Spark SQL input

`sv.sql(query, dialect="spark")` reads Spark SQL as Spark 4.3 computes it under the Spark profile's settings, ANSI mode among them ([#866](https://github.com/AlexanderNenninger/substrait-lean/issues/866)). The first slice covers `SELECT`, `WHERE`, `GROUP BY`, `HAVING`, joins, `ORDER BY`, `LIMIT`, set operations, comparisons, logic, `CASE`, `coalesce`, integer arithmetic, `||`, `length`, `count` (with an argument or `*`), `min` and `max`, over `INT` and `BIGINT`, booleans and strings, with order (`<`, `min`, `max`, `ORDER BY`) on integers only. Every other construct is refused with #866 named. A name that matches an input only in another case is refused, since the profile resolves names by their case. The report names the Spark version and the settings the reading assumes. Reading Spark SQL needs no JVM.

### The engine facts' schema and checklist live in `engines/`

`characterization/` is gone. Its files moved beside the engine packages whose facts they describe: `engines/README.md` (how facts are judged), `engines/fact.schema.json`, `engines/areas.json` and `engines/case-differences.json`, and the DuckDB replay's baseline to `engines/duckdb/replay/benchmarks.json`. The schema's `$id` is now `https://github.com/AlexanderNenninger/substrait-lean/engines/fact.schema.json`; a fact document elsewhere that names the old `$id` or path updates it.

### `sverify.testing.inline_tables` reads nested columns right

`inline_tables` gave an empty list or a NULL the type of its Python value, not its column's, and inlined every value of a row where the plan reads fewer columns: with a nested column the checker called the plan ill-formed. Each value now takes its column's type from the read, and a row may be a mapping from column name to value, of which the columns the plan reads are taken ([#2715](https://github.com/AlexanderNenninger/substrait-lean/pull/2715)).

### Date arithmetic no longer reads `time_interval_months`

`time_interval_months` is the choice for months added to a TIME, which sverify refuses. Its scope covered every date and timestamp addition, so under an engine's own profile (`semantics="polars"`, `"spark"`) the value of `date + INTERVAL n MONTH` was left open. The option now applies to no call. Plans verified under the portable semantics are unchanged ([#2545](https://github.com/AlexanderNenninger/substrait-lean/issues/2545)).

## 0.9.0 (2026-11-24)

Known issue: a `RANK`, a top-n or a window partition over a double `SUM` or `AVG` can be reported proved on Polars and Spark, although the engine may order near-equal sums differently ([#2573](https://github.com/AlexanderNenninger/substrait-lean/issues/2573)). It is present since 0.8.0, and the fix is planned for 0.9.1.

The last release before 1.0's candidate: the public API has one name for each concept, with no deprecated aliases, the exit codes run from the best to the worst, each engine is an extra of its own, and every format sverify writes is bumped once. "Breaking changes" collects what a job has to change, and the breaking entries follow it, before the others.

### Breaking changes

This list says what an upgrade from 0.8.0 changes in a job, and the breaking entries after it give each change with its migration note. 0.9.0 keeps no deprecated alias. A renamed or removed name raises `AttributeError`, `TypeError` or `ImportError`, and the formats Sverify reads back read their earlier versions too ([stability.md](stability.md)).

#### Install

- `pip install sverify` installs no engine to run plans on, DuckDB included.
  Add the engine you run: `sverify[duckdb]`, `sverify[polars]`,
  `sverify[spark]`, or `sverify[all]`. `sv.verify`, the SQL dialects and
  `report.to_sql` work without one.
- Each engine package covers the minor release its facts were probed at:
  `duckdb>=2.0.0,<2.1`, `polars>=2.1.0,<2.2`, `pyspark>=4.3.0,<4.4`. A run on
  another patch of that minor warns (`EngineVersionWarning`); a run on
  another minor raises `EngineVersionError`.
- Python 3.12 or later.
- `sverify-dbt` is released at the same version and pins `sverify==<version>`.

#### Command line

The exit codes run from the best to the worst, so the worst of several runs
is their maximum. `sverify.cli.ExitCode` names them:

| Outcome | 0.8.0 | 0.9.0 |
|---|---|---|
| proved | 0 | 0 |
| not proved | 1 | 1 |
| usage | 2 | 2 |
| unsupported | 3 | 3 |
| refused: no route to the engine | 3 (with unsupported) | 4 |
| budget exceeded | 4 | 5 |
| quarantined | 5 | 6 |
| held | 5 (with quarantined) | 7 |
| error | 6 | 8 |

- `--json` and `--output-format` are removed: write `--format json`, or
  `--format X`.
- `sverify contract export` drops `--format odcs`.
- `check --require-proved` exits 1 for a node whose postconditions are only
  checked on the data.
- `sverify check query.sql --schema schemas.yaml` checks a bare SQL file.

#### Python names

Old → new, with no alias. "One name for each concept in the public API" below has the
complete list, and "Breaking: deprecated aliases are removed" and "The deprecated
names are gone" the removals.

| 0.8.0 | 0.9.0 |
|---|---|
| `Report.proved` | `Report.verdict`, a `sverify.Verdict` |
| `sverify.types.Observation` | `sverify.types.Lenses` |
| `sverify.types.CheckedCondition` | `sverify.types.Postcondition` |
| `sverify.types.RefreshReport` | `sverify.types.BatchRefresh` |
| `SqlError`, `OdcsContract`, `SqlFrontEnd` | `SQLError`, `ODCSContract`, `SQLFrontEnd` |
| `Issue.hint_needs`, `Issue.suggested` | `Issue.suggested_requires`, `Issue.needs` |
| `CheckedCondition.suggested` | `Postcondition.needs` |
| `Route.kind`, `.reason`, `.facts`, `.proved_facts`, `.version` | `Route.taken`, `.why`, `.engine_facts`, `.theorem_facts`, `.probed_version` |
| `Contract.profile`, `Stored.profile` | `semantics` |
| `Stored.where`, `Stored.where_key` | `location`, `location_key` |
| `SinkWrite.inserted`, `.deleted` | `inserts`, `deletes` |
| `SourceBatch.trusted`, `.kind` | `assumes`, `mode` |
| `RetentionReport.view` | `RetentionReport.node` |
| `FlightSource(secret=)`, `FlightSource(token=)` | `FlightSource(credentials=)` |
| `Upstream.why_unverified`, `Upstream.evidence` | `Upstream.why`, `Upstream.assertions` |
| `sverify.engines.run(con, plan_json)` | `run(con, plan)` |
| `sverify.from_substrait`, `substrait_export.recheck` | `sverify.Report.from_substrait` |
| `sverify.Changes` | `sverify.io.Changes` |
| `from sverify.contracts import unique, Report, ...` | `sverify` and `sverify.types` |
| `sverify.io.FlightLog` | `sverify.testing.FlightLog` |
| `Sink.committed()` | `Sink.contract(version=None)` |
| `sverify.errors.Unsupported`, `NotIncremental` | `UnsupportedError`, `NotIncrementalError` |
| `Connection.arrow`, `Connection.ibis` | `con.get`, `con.rows`, `con.put`; `con.table(name).get_backend()` |
| `.last_report` | `.report` |
| `deterministic=` | `reproducible=sv.equivalent()` |
| `run_sharded(float_order="any")` | `run_sharded(reproducible=sv.equivalent(floats="plan"))` |
| `sv.sql(query, as_=)` | `sv.sql(query, name=)` |
| `arrives_within(col, days=, ...)` | `arrives_within(col, within)` |
| `rows_per(["a", "b"], 3)` | `rows_per("a", "b", at_most=3)` |
| `SVERIFY_CHECK`, `SVERIFY_PREBUILT_CHECK`, `SVERIFY_SPILL_DIRECTORY` | `SVERIFY_CHECKER`, `SVERIFY_PREBUILT_CHECKER`, `SVERIFY_TEMP_DIRECTORY` |

`bool(report.verdict)` raises `TypeError`: compare with the verdict you
expect. `SinkChange` takes keywords, and
`RefreshReport.diffed` is a dict of node to reason.

#### Defaults that changed

- Checks on data run the proved plan on the engine of the table's
  connection, where they went through Ibis. A condition outside the model
  now raises `UnsupportedError`. Sverify's own DuckDB connections, those of
  `sv.connect()` among them, run at the time zone UTC.
- `Report.run` runs the rewritten plan where one of seven proved rewrites
  applies and the preconditions were checked on the data;
  `run(optimize=False)` keeps the plan as written.
- The default observation reads `-0.0` and `0.0` as one value, every NaN as
  one, and a list's elements as a multiset; `elements="sequence"` observes
  their order.
- `Report.run` compares each table it reads with the schema the plan was
  verified for, and refuses a mismatch before a row is read.
- Under `semantics="reference"`, DuckDB SQL's `CAST(x AS <integer>)` of a
  double or a decimal is refused, since DuckDB rounds where the reference
  truncated: write `CAST(round(x) AS BIGINT)`, `floor` or `ceil`.
- A Polars or Spark run no longer runs the plan on DuckDB first, and
  `requires` are checked on the run's own engine.

#### Formats

Each changed format is bumped once. Sverify reads the earlier versions of
the formats it reads back ([stability.md, The formats](stability.md#the-formats)).

| Format | 0.8.0 | 0.9.0 | What changed |
|---|---|---|---|
| Report JSON | 2 | 5 | `verdict`; `lenses`; a route's keys renamed as in the Python API |
| Sink contract record | 2 | 3 | `profile` is `semantics` |
| Substrait export manifest | 2 | 3 | follows `Report.lenses` |
| OpenLineage facet `sverify_contract` | 1 | 3 | follows `Report.lenses`; a route's `kind` is `taken` |
| Command line JSON | 1 | 2 | a write's `inserts` and `deletes`; a fix's `why` |
| Refresh report JSON | 1 | 2 | as the command line's |
| Quarantine record | 1 | 1 | unchanged |

A job that reads the command line's or the refresh report's JSON reads the
new keys.

#### sverify-dbt

- `sverify-dbt check --format json` prints the envelope of
  `sverify check --format json`; its models are `items`.
- It exits as `sverify check` does, and its `--fail-on` levels nest:
  `contract`, `unproved`, `refused`.
- Statuses are snake_case (`"not_proved"`, `"not_checked"`),
  `sverify_dbt.Needed` is `NeededTest`, and `CheckResult.proved` is
  `proved_tests`.


### Breaking: the default observation reads one zero and list elements as a multiset

Where `ensures` names no observation (`Report.lenses`, a sink's `reproducible`), `-0.0` now equals `0.0` and every NaN equals every other (`zeros="canon"`), and the order of a list's elements is not observed (`elements="multiset"`), as the order of rows is not ([#1285](https://github.com/AlexanderNenninger/substrait-lean/issues/1285), [the default observation](core-semantics.md#the-default-observation)). Engines then run a plan as written where only the sign of a zero differs, with no zero-sign shim (`DuckDB`'s `round(-0.4)` may return `-0.0`); a contract that observes the signs (`sv.equivalent(floats="plan")` names zeros exact) keeps the shim. The order of elements counts with `elements="sequence"`; an `ORDER BY` inside the aggregate is what makes it determined there, and it does not raise the level. Every list is read as a multiset under the default, also one whose order the plan fixes (a literal, a sorted list, a split). `Report.observation` and its JSON (`equivalence`) show the new levels, so a report stored before reads as the new default where it carried none. A contract that names `sv.equivalent(...)` keeps every component it does not name exact, as before. The checker reads `elements="multiset"` for `Report.deterministic` in a follow-up: until then an unordered `collect` still reports a tie place. An unordered `string_agg` is one at every observation, since its value is a string.

### Breaking for raw SQL: an integer cast of a double under the default semantics

Under the default semantics (`"portable"`), `CAST(x AS <integer>)` of a double in DuckDB SQL is refused by the lift ([D54](decisions.md#d54-the-lift-refines-the-dialect), #1484), where it truncated and DuckDB rounds half to even. Write `CAST(round(x) AS BIGINT)`, `CAST(floor(x) AS BIGINT)` or `CAST(ceil(x) AS BIGINT)`, which mean the same on both; the error names them. A decimal's cast lifts as DuckDB rounds it, half away from zero (#322). The Ibis frontend's cast still truncates (R9).

`Report.dialect_differences` lists where the reference reads a DuckDB SQL text differently from DuckDB on a value and the lift does not refuse it: `corr` of one pair or of a side whose values are all equal (NULL here, NaN on DuckDB). Each entry has the construct, where it is, both readings, an example and the spellings that mean the same. `str(report)` prints them as notes, `to_json` carries them, and the verdict is unchanged. The list is empty under `semantics="duckdb"` and for an Ibis transformation.

### `Report.verdict` replaces `Report.proved` (breaking)

`Report.proved`, a boolean, is removed with no alias. `Report.verdict` is a `sverify.Verdict`: `proved` (every postcondition holds and no run raises), `proved_with_checks` (the same, but a run stops where a check of `Report.assumed` fails on the data) or `unproved`. `bool(report.verdict)` raises `TypeError`, so `assert report.verdict` cannot pass on `unproved`; compare with the value you expect. `Report.run` and `on_unproved` treat both proved values as the old `proved`. `Postcondition.proved` stays a boolean. The report's JSON holds the value in `verdict` (format 2 held the first line of `str(report)`, which `summary` holds now), and `proved` stays, derived from `verdict`, until 2.0. The report's JSON is format 5 in this release, and `Report.from_json` reads formats 2 to 4. sverify-dbt's `CheckResult.proved` (a list) is renamed `proved_tests` for one name per concept ([#1484](https://github.com/AlexanderNenninger/substrait-lean/issues/1484), finding 6).

### Breaking: `Sink.keeps_retired` is a plain class attribute (#2081)

`keeps_retired` is the one name a custom sink sets to say it keeps the rows a
view retires (`keeps_retired = True`). The deprecated property that read the
internal `_keeps_retired` is removed; nothing changes for a sink that already
sets `keeps_retired`.

### `semantics="portable"`, and lenses in the report's words

Breaking. The semantics every engine reaches is called `"portable"`:
`sv.verify(..., semantics="portable")` is the default, `Report.semantics`
and a route's `profile` say `"portable"`, and `sv.sql(..., semantics=...)`
takes `"duckdb"` or `"portable"`. `"reference"` is refused, with the list of
names `verify` takes. The reference profile keeps its name in the theory
(`Profile.reference`, `docs/core-semantics.md`). The SQL lift's profile
constant `sverify.sql_lift.REFERENCE` is `PORTABLE`.

Reports, Substrait manifests and sinks' contract records written before
1.0 say `"reference"`, and read as `"portable"`: a sink resumes, and its
plan's digest is unchanged ([docs/stability.md](stability.md)).

Messages say "lenses" where they said "the observation": "no engine
meets the lenses' tolerance", "depends on floats, which the lenses ignore".
([#2081](https://github.com/AlexanderNenninger/substrait-lean/issues/2081),
[#1288](https://github.com/AlexanderNenninger/substrait-lean/issues/1288))

### Breaking: deprecated aliases are removed (#2081, #1288)

A name that warned with a `DeprecationWarning` since 0.x is gone, and the old
form raises. `docs/stability.md` states the 1.0 policy: a renamed or removed
name is not kept as an alias.

| Removed | Write instead |
| --- | --- |
| `sverify.Changes` | `sverify.io.Changes` |
| `sverify.from_substrait(...)` | `sverify.Report.from_substrait(...)` |
| `sverify.io.FlightLog` | `sverify.testing.FlightLog` |
| `Sink.committed()`, and a sink that overrides it | `Sink.contract(version=None)`; override `contract` |
| `Sink.view`, `SinkChange.native` | none: they were internal |
| `IcebergSink.create_options_ignored` | none: it was internal |
| `DeltaSink.maintain(vacuum=)` | `maintain(vacuum_retention=)` |
| `IcebergSink.maintain(expire=)` | `maintain(snapshot_retention=)` |
| `FlightSource(token=)` | `FlightSource(credentials=...)` |
| `run_sharded(float_order="any")` | `run_sharded(reproducible=sv.equivalent(floats="plan"))` |
| `sv.sql(query, as_=...)` | `sv.sql(query, name=...)` |
| `arrives_within(col, days=, hours=, minutes=, seconds=)` | `arrives_within(col, within)`, a `timedelta` or ISO 8601 duration |
| `rows_per(["a", "b"], 3)` | `rows_per("a", "b", at_most=3)` |
| `SVERIFY_PREBUILT_CHECK` | `SVERIFY_PREBUILT_CHECKER` |

The remaining aliases (`errors.Unsupported`, `Connection.arrow`, the
environment variables of the checker and the spill directory, and others) are
removed too, in "The deprecated names are gone".

### Composite foreign keys

`sv.references` takes several columns, as `sv.key` does:
`sv.references("street", "zip", to=[addresses.street, addresses.zip])`, or
`to=("addresses", ["street", "zip"])`. A row whose parts are all non-NULL
must match one row of the referenced table on every part (SQL's MATCH
SIMPLE). The data check, `sv.testing.cases`, the Substrait export and the
ODCS export and read handle it, and `odcs.read` now reads composite
relationships ([#2223](https://github.com/AlexanderNenninger/substrait-lean/issues/2223)).

A pair of columns that do not compare is refused at `verify`, for one column too.

Breaking: `References` has the fields `cols`, `table` and `others` (tuples),
in place of `col` and `other`. A report exported before this change reads back
only once exported again.

### Checks on data run the proved plan by default (breaking)

A check of `requires` on bound inputs, of `on_unproved="check"` on an output, of a batch at a refresh and of `Report.check_inputs` now runs each condition's plan, as the checker wrote it, on the engine of the table's `sverify.connect()` connection when no engine is named (`check_engine=None`), where it went through Ibis ([F219](ledger.md#f219), [#2342](https://github.com/AlexanderNenninger/substrait-lean/issues/2342)). The count then has the reference's meaning on every engine. A condition outside the Lean model, which Ibis evaluated before, now raises `UnsupportedError` with the reason: write it in the subset `verify` reads. A table of another Ibis backend is still checked by Ibis there.

sverify's own DuckDB connections use the time zone UTC, so an instant (a UTC-zoned timestamp) comes back zoned UTC on a host in another zone. It used to come back in the host's zone, which the written plans refuse. A connection from `sv.connect()` is one of them: raw SQL run on it now runs at the time zone UTC, which shows where a `TIMESTAMPTZ` becomes text or a calendar value. Your own DuckDB connections keep theirs.

### `RefreshReport` is `BatchRefresh`, and `SinkChange` takes keywords (breaking)

`sverify.types.RefreshReport`, what one batch did to a node's state (`StageRefresh.report`), is renamed `BatchRefresh`, beside `Refresh`, `StageRefresh` and `SourceRefresh`, with no alias: `Report` names a verification only. `SinkChange` takes its arguments by keyword, like the other result types; a custom sink reads one and never builds it, so only a test that builds one changes (`SinkChange(view=..., contract=..., schema=..., change=...)`). `docs/stability.md` says that `sv.connect()` returns a `sverify.engines.Connection`, and the engines guide pairs `semantics=` with `engine=` ([#2343](https://github.com/AlexanderNenninger/substrait-lean/issues/2343)).

### `Report.from_substrait` is the one way to read a stored plan back (breaking)

`sverify.substrait_export.recheck` and `sverify.substrait_export.from_substrait` are removed with no alias: `sv.Report.from_substrait(data)` reads an export and proves its contract again, as before ([#2344](https://github.com/AlexanderNenninger/substrait-lean/issues/2344)).

### One name for each concept in the public API (breaking)

The 1.0 naming sweep ([#2345](https://github.com/AlexanderNenninger/substrait-lean/issues/2345), ruling 263) gives each concept one name across the Python API, the formats and the command line. No old name stays as an alias: each raises `AttributeError`, `TypeError` or `ImportError`, or is a key a reader of the new format maps. A `reason` is a code and `why` is words, in the Python API and the JSON sverify writes per run; a stored table's columns and record keys keep their names, so the quarantine table's `_reason` and its record's `reason` stay (`docs/stability.md`, ruling 264).

Python names, old → new:

- `sverify.types.Observation` → `sverify.types.Lenses`, as `Report.lenses` names it.
- `sverify.types.CheckedCondition` (the items of `Report.ensures`) → `sverify.types.Postcondition`: "check" reads data (F219).
- `sverify.errors.SqlError` → `SQLError`, `sverify.odcs.OdcsContract` → `ODCSContract` and `sverify.profiles.SqlFrontEnd` → `SQLFrontEnd`: an acronym is capitals in a public name, as in `SQLStep`.
- `Issue.hint_needs` → `Issue.suggested_requires`, as `Report.suggested_requires`.
- `Route.kind` → `Route.taken`; `Route.reason` → `Route.why`; `Route.facts` → `Route.engine_facts`; `Route.proved_facts` → `Route.theorem_facts`; `Route.version` → `Route.probed_version`, beside `Route.unprobed_version`.
- `sverify.io.Contract.profile` and `Stored.profile` → `semantics`, as `Report.semantics`.
- `Stored.where` and `Stored.where_key` → `location` and `location_key`, as `Sink(location=)`.
- `SinkWrite.inserted` and `SinkWrite.deleted` → `inserts` and `deletes`, as `SourceRefresh`.
- `SourceBatch.trusted` → `assumes`, as `Source(assumes=)`, and `SourceBatch.kind` → `mode`, as `SourceRefresh.mode`; `SourceBatch.from_changes(trusted=, kind=)` → `(assumes=, mode=)`, and `SourceBatch.from_snapshot(reason=)` → `(why=)`.
- `RetentionReport.view` → `RetentionReport.node`.
- `FlightSource(secret=)` → `FlightSource(credentials=)`, as every other source. The token is now named in the refresh's `credentials`, as every source's are.
- `sverify.odcs.Unread.reason` → `Unread.why`.
- `sverify.openlineage.Upstream.why_unverified` → `Upstream.why`, and `Upstream.evidence` → `Upstream.assertions`.
- `sverify.engines.run(con, plan_json, ...)` → `run(con, plan, ...)`, as `run_sharded(plan, ...)`.
- `Postcondition.checker_ignores`, `Report.check_asof_pairs` and `Report.check_margins` are internal now: `Postcondition.ignores` is the public view, and `Report.run` calls the other two.

Formats, each bumped once; the two that sverify reads back, the report and the sink record, are read in their earlier formats too:

- The report's JSON is format 5. A route's keys `kind`, `reason`, `facts`, `version` and `proved_facts` are `taken`, `why`, `engine_facts`, `probed_version` and `theorem_facts`. `Report.from_json` reads formats 2 to 4.
- The sink's contract record is format 3. Its key `profile` is `semantics`. `Contract.from_json` reads formats 1 and 2.
- The OpenLineage facet `sverify_contract` is format 3. Its route's `kind` is `taken`, as in the report JSON; its `_schemaURL` is `…/schemas/openlineage-contract-facet/3.json`.
- The command line's JSON is format 2, and the refresh report's JSON (`Refresh.to_json`) is format 2. A write's `inserted` and `deleted` are `inserts` and `deletes`, and in the command line's JSON a fix's `reason` (`check --fix`, `--diff`) is `why`. The refresh report's `$schema` is `…/schemas/refresh/2.json`. Jobs that read these documents read the new keys.

Command line: `--json` is removed. Write `--format json`. `sverify-dbt check --format json` writes format 2 of the same document.

Messages follow the names. A refresh that finds the stored state verified under other semantics says "the plan was verified under semantics='duckdb', and is now under semantics='portable'", and `sverify check --against-sink` says "(semantics='portable' then, 'duckdb' now)". A retention line names the node.

### `sverify.contracts` re-exports nothing (breaking for its imports)

`sverify.contracts` is internal, and it no longer re-exports the 40 names it took from `sverify.conditions` and `sverify.report`. An import such as `from sverify.contracts import unique, Report` raises `ImportError`. Import from the public modules: `sverify` (`sv.unique`, `sv.max_rows`, `sv.references`, `sv.rows_per`, `sv.arrives_within`, `sv.approx`, `sv.Report`) and `sverify.types` (the condition and report types, such as `Unique`, `Needed`, `Issue`). `docs/stability.md` lists the public modules ([#2410](https://github.com/AlexanderNenninger/substrait-lean/pull/2410), [#2081](https://github.com/AlexanderNenninger/substrait-lean/issues/2081)).

### Breaking: exit codes run from the best to the worst (#2458)

`sverify check`, `refresh` and `explain` (and the `exit` of their JSON) number
their exit codes by severity, so the worst of several runs is their maximum.
`sverify.cli.ExitCode` names them, and `sverify-dbt` and the pipeline
template's `lake.py` read it.

| Outcome | 0.8.0 | Now |
|---|---|---|
| proved | 0 | 0 |
| not proved | 1 | 1 |
| usage | 2 | 2 |
| unsupported | 3 | 3 |
| refused (no route to the engine) | 3 (with unsupported) | 4 |
| budget exceeded | 4 | 5 |
| quarantined | 5 | 6 |
| held | 5 (with quarantined) | 7 |
| error | 6 | 8 |

### Status names each node's mode and why it recomputes (breaking: `RefreshReport.diffed`)

`Status` and the refresh report name how each node is maintained: "delta rules", "state per group", "touched groups", "touched frames" or "recompute and diff". A node that is recomputed and diffed says which operator causes it, in `NodeStatus.recomputed` and in the refresh summary. `RefreshReport.diffed` changes from a list of view names to a dict of view to reason: indexing and `.append` no longer work, iteration, truthiness and `len` do (#742).

### Breaking: two more exit codes; `check --require-proved`; relaxations in the JSON (#881 S1, S2, 1.3)

- `sverify` exits 3 only for a construct outside the model. A proved node with
  no route to the engine (`refresh`) exits 4, `status` `"refused"`. A refresh
  that held a node exits 7, `status` `"held"`; 6 is for rows quarantined.
  `cli.schema.json` allows `exit` up to 8, and the codes run from the best to the
  worst (#2458).
- `sverify check --require-proved` exits 1 for a node whose unproved
  postconditions are only checked on the data (`on_unproved="check"`), with a
  `checked_only` finding that `sverify explain` describes. The pipeline
  template's check workflow passes it.
- Each item of the JSON has `relaxations`, the settings of its transform that
  weaken the gate (`on_unproved="check"`, `on_inferred="ignore"`, `"off"` or
  `"warn"`, `check_requires=False`), for a CI step to diff between base and head.
- A report's text for an assumed-finite operation says the plan raises and
  commits nothing on overflow, where it said the data is refused before the run.
- `docs/stability.md` says what the promise covers of the checker binary.

### Breaking: `--output-format` removed (#881 S5)

`sverify` and `sverify-dbt check` take `--format`. Replace
`--output-format X` with `--format X`. `sverify` no longer takes `--json`
("One name for each concept in the public API"); `sverify-dbt check` still does.

### `Report.needs` is the one name; result and IO dataclasses are keyword-only

Breaking. `Report.needed`, `Report.needed_text` and `Report.needed_conditions`
are removed: read `Report.needs` (`Needed.label`, `.text`, `.condition`). The
old names of `Report`'s internal fields (`depends`, `epsilon`, `transfer` and
the 28 others) and `Report.plan` (`Report.internal_plan`) no longer read with
a `DeprecationWarning`; 1.0 keeps no alias
([#2081](https://github.com/AlexanderNenninger/substrait-lean/issues/2081)).

`Report`, `Contract`, `Batch`, `Snapshot`, `SourceBatch` and `SinkWrite` take
keyword arguments only, so a field added in 1.x breaks no caller. sverify
builds `Report` and `Contract`; a source or sink of your own builds the other
four, by keyword: `Batch(table=rows, cursor=n)`.

`sverify.odcs.UnreadRuleWarning` and `sverify.openlineage.LineageWarning`
derive from `SverifyWarning`, so `warnings.simplefilter("error",
SverifyWarning)` covers every warning sverify gives.

A precondition checked on data with `check_engine=` counts the rows that
break it inside the engine: 8 ms on 5 million rows on DuckDB, where it took
187 ms
([#881](https://github.com/AlexanderNenninger/substrait-lean/issues/881)).

### One verb for proving, and the plan layer in a module of its own

Breaking.

- `ContractedTransform.check(...)` is `ContractedTransform.verify(...)`: "verify"
  proves (`sv.verify`, `.verify`), and "check" reads data (`check_requires`,
  `Report.check_inputs`, `proved_with_checks`). The commands keep their names:
  `sverify check` and `sverify-dbt check` verify a project.
- `on_unproved="runtime"` is refused; write `on_unproved="check"`.
- The plan layer moved to `sverify.engines.plan`, outside the 1.x promise:
  `to_sql`, `substrait_json`, `written_plan` and `delta_plans`. Import them
  from there; `sverify.engines` no longer has them. `sverify.engines.create_table`
  and `table_rows` are gone (`con.create`, `con.rows`), and so is
  `sverify.engines.Unsupported` (`UnsupportedError`).
- `sverify.errors` says which exceptions keep a built-in base, and the bases
  are fixed for 1.x.
- `sverify check --fix` and `--diff` say that the preconditions they write
  narrow the input each node accepts.

([#881](https://github.com/AlexanderNenninger/substrait-lean/issues/881))

### Breaking: sverify-dbt prints sverify's JSON document, and takes only sverify's public API

`sverify-dbt check --format json` prints the envelope of `sverify check --format json` (`format`, `sverify`, `command`, `exit`, `status`, `items`, `findings`, `error`), with the dbt version and adapter beside it. The models are now `items`, no longer `models`: a script reading `.models` must read `.items`. Each model is an item (`status` `refused` for a model sverify cannot read, added to the schema) and each unproved test a finding with sverify's code, which `sverify explain` takes. A failed check prints the envelope with its `error` as well. sverify-dbt catches `UnsupportedError` for a refusal instead of every `ValueError`, and a test lists the few names it still takes outside the public API ([#891](https://github.com/AlexanderNenninger/substrait-lean/issues/891)).

### sverify-dbt's result types take keywords and say statuses in snake_case (breaking)

Before 1.0 freezes them ([#891](https://github.com/AlexanderNenninger/substrait-lean/issues/891) 2.6), sverify-dbt's result types match sverify's. No old name stays as an alias.

- A test's or constraint's `status` is `"pending"`, `"proved"`, `"not_proved"` or `"not_checked"` (`sverify_dbt.result.Status`), where it was `"not proved"` and `"not checked"`. This holds in `TestResult.status`, `ModelResult.by_status(...)` and the tests of each item in `sverify-dbt check --format json`. The text report keeps its words.
- `sverify_dbt.Needed` is `NeededTest`, since `sverify.types.Needed` is another class, and its `because` is `why`.
- `Suggestion.because` (from `CheckResult.suggestions()`) is `Suggestion.why`, a `list[str]`.
- `TestResult`, `NeededTest`, `ContractIssue`, `ModelResult`, `CheckResult` and `Suggestion` take keyword arguments only.
- `CheckResult.tests` and `CheckResult.relations`, the manifest's nodes, are internal (`_tests`, `_relations`).

### A postcondition that reads an unbounded double is refused with its exit

A route to an engine ran a postcondition that read a double with no bound on its distance to the reference (a mean or `SUM` without a row cap) while refusing the same postcondition on a double with a bound, so `avg <= 100` ran uncapped and was refused with `sv.max_rows(1000)`. The checker's engine-robustness now keeps only the sign of such a column, and the route refuses what reads more, naming `sv.approx(...)` and the row cap. What reads only the sign (`_.total >= 0`) runs as before ([#1045](https://github.com/AlexanderNenninger/substrait-lean/issues/1045)).

### Routes, profiles and typed values in the tour

An explicit `route=` that does not apply now names how to reach the engine: verify under `semantics="reference"`, or pass `route="auto"` ([#1046](https://github.com/AlexanderNenninger/substrait-lean/issues/1046)). The tour shows `semantics="polars"` and the refusal ([chapter 5](notebooks/05_pipelines_and_engines.py)) and a decimal's scale and an unsigned column's refusal ([chapter 4](notebooks/04_contracts.py), [#1050](https://github.com/AlexanderNenninger/substrait-lean/issues/1050)). `docs/proofs.md` names the theorem each route and class rests on.

### A tour chapter on engines

The tour has a seventh notebook, [Engines](notebooks/07_engines.py): one proved plan runs on DuckDB, Polars and Spark, its routes are read, the plan is written as Spark SQL, and two refusals are followed to their exits ([#1047](https://github.com/AlexanderNenninger/substrait-lean/issues/1047)).

### Two more refusals name their exit

A Delta sink whose table has constraints the view does not guarantee says to add them to the view's `ensures` or drop them from the table; an incremental view over preconditions that were not proved says to state them in the `ensures` of the transformation that produces those inputs
([#1048](https://github.com/AlexanderNenninger/substrait-lean/issues/1048), [#1051](https://github.com/AlexanderNenninger/substrait-lean/issues/1051)).

### Contracts, export and sinks in the tour

Chapter 4 shows `sv.rows_per` beside `sv.max_rows` ([#1057](https://github.com/AlexanderNenninger/substrait-lean/issues/1057)), chapter 5 stores a sum of doubles under exact bits and under a tolerance ([#1048](https://github.com/AlexanderNenninger/substrait-lean/issues/1048)), and `docs/getting-started.md` says what the Substrait export rests on ([#1053](https://github.com/AlexanderNenninger/substrait-lean/issues/1053)). `docs/teaching.md` lists each answer.

### A tour chapter on sverify-dbt

The tour has an eighth notebook, [Your dbt project](notebooks/08_dbt.py): a small dbt project is compiled and checked with `sverify_dbt.check`, a test it cannot prove is read through its counterexample and fixed in the model, the proved tests go into a selector for `dbt build`, and two refusals are followed to their exits. The published notebooks pin `sverify-dbt` to the release with `sverify` ([#1055](https://github.com/AlexanderNenninger/substrait-lean/issues/1055)).

### Refusals of data and composition name their exit

A composition that fails now ends with "state it in the producer's `ensures`, or set `on_unproved="check"`"; data that breaks a key, a row cap or a stated precondition names `on_violation="quarantine"` or `"hold"`; the CLI's time-budget message names `--timeout` and `SVERIFY_TIMEOUT`
([#1056](https://github.com/AlexanderNenninger/substrait-lean/issues/1056), [#1057](https://github.com/AlexanderNenninger/substrait-lean/issues/1057)).

### One place decides "proved"

`Report` alone combines a report's fields into "proved"; the CLI's status of a
discovered transform and the Substrait export now call it. The trusted-base
page lists that decision and every read after it, and a test fails where
another module starts deciding for itself
([#1088](https://github.com/AlexanderNenninger/substrait-lean/issues/1088)).

### How this project is built

`docs/how-this-is-built.md` says who writes and checks the project, what you can check without trusting anyone, where a person's judgement enters, how a change lands and how to disagree. The READMEs link it ([#1089](https://github.com/AlexanderNenninger/substrait-lean/issues/1089)).

### Upstream report lists what is filed and fixed

`upstream/REPORT.md` has a "Filed and fixed" table with each thread's link, the release that fixes it and how sverify handles it, the README links it, and CI warns when an open upstream thread has gone 90 days without a check ([#1091](https://github.com/AlexanderNenninger/substrait-lean/issues/1091)).

### Theorem cards for the three engine soundness theorems

`docs/theorems/duckdb_sound.md`, `polars_sound.md` and `spark_sound.md` say what each engine theorem assumes and leaves out, with examples whose routes and theorem names `test_readme.py` pins ([#1094](https://github.com/AlexanderNenninger/substrait-lean/issues/1094)).

### Theorem cards for `floatSumCR_mem`, `floatAvgCR_mem` and `comomentNum_nonneg`

The last cards of [#1094](https://github.com/AlexanderNenninger/substrait-lean/issues/1094): the bounds of a `SUM` and an `AVG` of doubles and the non-negative variance numerator, with examples whose verdicts `test_readme.py` pins. Every top-level theorem the issue lists has a card.

### Theorem card for `Rel.keys_sound`

`docs/theorems/keys_sound.md` says what a derived key means, what it assumes and what it leaves out, with three examples whose verdicts `test_readme.py` pins. `dbt/README.md` links it with `contract_sound` ([#1094](https://github.com/AlexanderNenninger/substrait-lean/issues/1094)).

### Theorem cards for `Rel.AllowedP_mono`, `Rel.refines_of_perm` and `Rel.optimize_refines`

Three more cards in `docs/theorems/`, each with an example whose verdict, route or rows `test_readme.py` pins ([#1094](https://github.com/AlexanderNenninger/substrait-lean/issues/1094)).

### Theorem cards for the refresh protocol

`docs/theorems/` has cards for `Refresh.no_corruption`, `Refresh.record_describes_table`, `Refresh.read_is_head`, `Refresh.monotone` and `Refresh.quiet`. They say what each assumes and leaves out; the first two have a Delta example whose summaries `test_readme.py` pins: a resumed refresh, a merge, and a replace after another application wrote the sink ([#1094](https://github.com/AlexanderNenninger/substrait-lean/issues/1094)).

### Theorem cards

`docs/theorems/` has a page for each theorem of the contract family (`contract_sound`, `contract_sound_all`, `contract_sound_allowed`, `contract_sound_allowed_closed`): what it says, what it assumes, the Lean statement line by line, what it rules out and doesn't cover, and an example that runs in CI ([#1094](https://github.com/AlexanderNenninger/substrait-lean/issues/1094)).

### `AND` and `OR` guard the next operand (D50)

`WHERE qty <> 0 AND total / qty > 1` is now proved: the SQL and Ibis frontends
lift an `AND` or `OR` over a raising operand so the operand runs only where the
earlier ones do not decide the result. `semantics="duckdb"` keeps DuckDB's
eager reading.

### A run records the engine settings it was checked under

Each route now carries the engine settings its profile assumes, as read from the session the run uses (`Route.settings`, and `settings` in the report JSON), so a run's record says what it ran under. The Spark session sverify starts is read back against `SPARK_CONF` before it runs anything, and refused with `EngineSettingsError` where a setting did not take, as when Spark hands back a session the process already had. A test now holds that an engine that raises commits nothing to a Delta, Iceberg or custom sink ([#1130](https://github.com/AlexanderNenninger/substrait-lean/issues/1130)).

### DuckDB's Lean half, a Lake package of its own

DuckDB's functions under its settings, the SQL printer's model and its
soundness, the black boxes and the casts from VARCHAR, its choice table and
the lowering's lemmas move into `engines/duckdb/`, the Lake package
`sverify-duckdb` with modules `Sverify.DuckDB.*`, beside its Python
distribution ([#1189](https://github.com/AlexanderNenninger/substrait-lean/issues/1189)).
It builds on the core, the analysis and engines-common alone, and CI checks
that it does. The generated lowering, `Engine.duckdb` and the lift stay in
the root package until the generators move. No theorem changed.

### DuckDB's lowering joins its Lean package

The lowering generator (`generate_lowering`, `Sverify.Engines.LoweringSearch`)
moves into engines-common, and DuckDB's lowering, its generated entries, its
cache and `Engine.duckdb` into `sverify-duckdb`
([#1189](https://github.com/AlexanderNenninger/substrait-lean/issues/1189)).
The package reads `check_generated` itself, and the root passes its own
setting on. The lift stays in the root package until its parser has a
package. No theorem changed.

### The frontend, a Lean package of its own

The Substrait JSON parser (`Parse`) and the builders of Substrait's JSON
(`SubstraitJson`) move into `frontend/`, the Lake package `sverify-frontend`
with modules `Sverify.Frontend.*`, which builds on the core and the analysis
alone ([#1189](https://github.com/AlexanderNenninger/substrait-lean/issues/1189)).
The lift from DuckDB's SQL (its generator, hints, cache and generated
entries) joins `sverify-duckdb`, which imports the frontend. DuckDB's Lean
half is now all in its package. No theorem changed.

### Polars's Lean half, a Lake package of its own

Polars's table, shims, profile and `Engine` value move into
`engines/polars/`, the Lake package `sverify-polars` with modules
`Sverify.Polars.*`, beside its Python distribution
([#1189](https://github.com/AlexanderNenninger/substrait-lean/issues/1189)).
It builds on the core, the analysis and engines-common alone, and CI checks
that it does. No theorem changed.

### Polars's Lean modules stand on the shared packages

Polars's Lean modules now import only the core, the analysis, engines-common
and each other ([#1189](https://github.com/AlexanderNenninger/substrait-lean/issues/1189)).
The lowering machinery (`Sverify.Engines.Lowering`) and what an engine's
model is sound for (`Sverify.Engines.Sound`) join engines-common,
`Profile.reference_faithful` joins the analysis (`Sverify.Analysis.ProfileImpl`),
and `Expr.floorDivOf`/`Expr.floorModOf` join the core. Polars's table and
`Engine` value get modules of their own (`PolarsTables`, `PolarsEngine`). No
theorem changed.

### Spark's Lean half, a Lake package of its own

Spark's table, shims, profile and `Engine` value move into `engines/spark/`,
the Lake package `sverify-spark` with modules `Sverify.Spark.*`, beside its
Python distribution
([#1189](https://github.com/AlexanderNenninger/substrait-lean/issues/1189)).
It builds on the core, the analysis and engines-common alone, and CI checks
that it does; it no longer imports Polars's shims. No theorem changed.

### Substrait's profile, a Lean package of its own

`Profile.substrait`, the YAMLs' own looseness, moves into `engines/substrait/`,
the Lake package `sverify-substrait` with modules `Sverify.Substrait.*`, on the
core alone ([#1189](https://github.com/AlexanderNenninger/substrait-lean/issues/1189)).
`verify(semantics="substrait")` is unchanged. With it, every engine's and
Substrait's Lean half is a package of its own. No theorem changed.

### The core's rounding is proved to meet the float bounds' standard model

The bounds in `float-bounds/` are proved for any rounding that meets the
standard model, and the core rounds with integer codes. A new library,
`float-bounds/FloatBridge`, proves that the core's rounding is such a model
and agrees with the codes on every value the core rounds
([#1196](https://github.com/AlexanderNenninger/substrait-lean/issues/1196)),
one step of the link between the two that was trusted.

### Kahan's sum and DuckDB's constant runs are proved within the sum bound

Sverify now proves the bound on an engine's double `SUM` for the last two
summation orders it took as given: Kahan's compensated sum (`COMPENSATED`,
Polars's grouped sums) and DuckDB's constant runs added as one product
(`SCALED_CONSTANT`). Both algorithms are written on the core's codes and
proved to meet `SumOrder` through the float-bounds bridge
(`KahanSums.sumOrder`, `FloatSumsK.sumOrder`,
[#1196](https://github.com/AlexanderNenninger/substrait-lean/issues/1196)).
What stays trusted is that the engine runs the algorithm its fact names.

### The Ibis producer's and the Substrait export's refusals say what to do

A construct the Ibis producer does not read ends with a rewrite ("rewrite it with a supported operation or column type"), and `to_substrait` refusals end with a fix: a malformed plan says to export one sverify produced, a missing checker feature to rebuild `substrait-check` from the same commit, an unverified report to fix what it names and verify again ([#1205](https://github.com/AlexanderNenninger/substrait-lean/issues/1205)).

### Five more refusals name what to do

An unparseable SQL model, a secret path without its mount or vault, a missing
secret-server address, an HTTP error from the secret server and a Snowflake
substring bound at 2^32 now end with the fix
([#1205](https://github.com/AlexanderNenninger/substrait-lean/issues/1205)).

### Ten more refusals say what to do

A HUGEINT literal, a `uuid` or other unsupported column type, a timestamp with a time zone, a list of decimals, `collect(include_null=True)`, truncating to a sub-second unit, a `VALUES` alias with too many names, a black-box call with the wrong argument count, an export with no matching Substrait impl and a streaming plan that falls back in memory under `streaming="require"` now end with the change that lifts them. `python -m sverify_dev.exits` counts the refusals that still name nothing (345 of 583); a test keeps the count from rising ([#1205](https://github.com/AlexanderNenninger/substrait-lean/issues/1205)).

### A refusal on Snowflake names its exit

A route refused because the checker cannot yet check under `semantics="snowflake"` now ends with the issue that lifts it ([#852](https://github.com/AlexanderNenninger/substrait-lean/issues/852)).

### The SQL lift's refusals say what to do

Each construct the SQL lift refuses now ends with something to do: a rewrite the lift reads (nine refusals about the query itself: an unresolved name, a table that is not an input, `HAVING` without `GROUP BY`, a misplaced or nested aggregate, a wrong argument count), or, for a construct it does not read yet, "write this step in Ibis", with the open issue that tracks the construct where there is one ([#319](https://github.com/AlexanderNenninger/substrait-lean/issues/319), [#322](https://github.com/AlexanderNenninger/substrait-lean/issues/322), [#342](https://github.com/AlexanderNenninger/substrait-lean/issues/342), [#348](https://github.com/AlexanderNenninger/substrait-lean/issues/348), [#350](https://github.com/AlexanderNenninger/substrait-lean/issues/350)). `python -m sverify_dev.exits` counts the refusals that still name nothing, and a test keeps the count from rising ([#1205](https://github.com/AlexanderNenninger/substrait-lean/issues/1205)).

### The SQL writer's refusals say what to do

A plan the SQL writer cannot write now ends with a fix or a way out: a malformed plan says to build it with sverify or fix it, and the other refusals say to rewrite the step or run the plan with another engine. `python -m sverify_dev.exits` counts the refusals that still name nothing, and a test keeps the count from rising ([#1205](https://github.com/AlexanderNenninger/substrait-lean/issues/1205)).

### `DECIMAL(38, 0) + DECIMAL(38, 0)` is typed

`verify` refused the sum of two `DECIMAL(38, 0)` columns because the inferred bound on them was a whole number past 64 bits, which reads as a HUGEINT. The bound is now a decimal literal, so the sum is typed as `DECIMAL(38, 0)` and its possible overflow is reported as an issue ([#1252](https://github.com/AlexanderNenninger/substrait-lean/issues/1252)).

### An Ibis table with a DuckDB ENUM column is refused

Ibis types a DuckDB `ENUM` as `string`, so a plan over an Ibis table bound to
a DuckDB backend was proved under text order, where DuckDB orders an `ENUM` by
declaration position
([#1253](https://github.com/AlexanderNenninger/substrait-lean/issues/1253)).
The DuckDB engine now reads the declared types of the base tables an Ibis
expression scans and refuses `UUID`, `ENUM`, `BIT` and `BIGNUM` columns with
the exit (`CAST(col AS VARCHAR)` in the source query). A plugin may set
`ProfilePlugin.refuse_declared_types` to do the same for its engine.

### DuckDB UUID, ENUM, BIT and BIGNUM columns are refused with their exit

Arrow exports a DuckDB `UUID` as text, and DuckDB compares a string with a
`UUID` by casting the string, so a plan read as text proved the wrong rows
([#1253](https://github.com/AlexanderNenninger/substrait-lean/issues/1253)).
Sverify now refuses a column by the type DuckDB declares for it, whatever
Arrow exports it as (`UUID`, `ENUM`, `BIT`, `BIGNUM`, also inside a list,
struct or map), and the message names the exit: read it as text with
`CAST(col AS VARCHAR)` in the source query. Three engine facts record what
DuckDB does (`duckdb-uuid-text-order`, `duckdb-uuid-string-cast`,
`duckdb-enum-order`).

### Polars tables no longer name a `column_divisor` shim

The Polars tables listed a `column_divisor` shim for `%` of doubles that nothing implemented. The row now says what the engine does: Polars refuses `%` of doubles until `Profile.polars` models the floored `%` ([#1270](https://github.com/AlexanderNenninger/substrait-lean/issues/1270)).

### Polars runs `%` of doubles natively under `semantics="polars"`

`Profile.polars` models Polars's `%` of doubles, `x - y * floor(x / y)` over Polars's own `/`, and the Polars engine runs it natively, for column and literal divisors alike ([#1270](https://github.com/AlexanderNenninger/substrait-lean/issues/1270), decision D41: `fp.mod` accepts `division_type: FLOOR`). A zero divisor and an infinite operand raise under the profile, where Polars gives NaN. Under the reference, `%` of doubles stays refused on Polars.

### Polars computes shifts, `ROUND` and `log(x, b)` natively

On Polars, `<<` and `>>`, `ROUND(x, d)` for `0 ≤ d ≤ 22` and `log(x, b)` run
as Polars expressions where they called Python per row or numpy per batch
([#1270](https://github.com/AlexanderNenninger/substrait-lean/issues/1270)).
The values are the same. On a million rows the shifts take 1 to 2 ms, down
from 56 to 109 ms.

### Polars runs no Python: `log10`, `log2` natively, five operations refused

Polars's translation no longer calls Python per row or numpy per batch for
what Polars cannot compute exactly
([#1270](https://github.com/AlexanderNenninger/substrait-lean/issues/1270)).
`log10` and `log2` run as Polars's own `ln(x) / ln(b)`, within 2.1 ulp of
libm's, which the plan's float bound states (polars-ulp-libm). On Polars these
are refused with the reason and another engine to run them on: `ROUND(x, d)`
outside `0 ≤ d ≤ 22`, `%` of doubles, `levenshtein`, and `replace`, `LIKE` and
`ILIKE` with a pattern that is not a literal. DuckDB and Spark run them as
before.

### Polars computes `replace`, `reverse`, `ascii`, `repeat` and `LIKE` natively

On Polars, `replace` with a literal pattern, `reverse`, `ascii`, `repeat`,
and `LIKE`/`ILIKE` with a literal pattern run as Polars expressions where they
called Python per row ([#1270](https://github.com/AlexanderNenninger/substrait-lean/issues/1270)).
The values are the same. On a million rows they take 1 to 29 ms, down from
97 to 184 ms. A pattern per row still takes the old path.

### Fixed: `rows="sequence"` needs a sort without ties

A postcondition that observes the rows as a sequence (`sv.equivalent(rows="sequence")`) used to run on an engine whenever the plan's result was sorted, also when the sort keys tied and the engines may order the ties differently. The checker now proves the sequence (`sequence_determined`, `check_sequence_determined_sound`) when the sort's columns contain a key of its input, none clustered, and the route refuses it otherwise. A contract that sorts on a non-key under `rows="sequence"` states a key (`sv.unique`) or observes `rows="ties permuted"` ([#1285](https://github.com/AlexanderNenninger/substrait-lean/issues/1285)).

### Added: `strings="casefold"` and `strings="ascii"`

`sv.equivalent(strings=...)` takes two more levels: `"casefold"` (Unicode's canonical caseless match) and `"ascii"` (the compatibility caseless match, keeping the code points below U+0080, so `søren` equals `sren`). The default stays `"exact"`. The levels are the ones Lean's `StringObs` has; [what they hide](core-semantics.md#what-the-string-levels-hide) ([#1285](https://github.com/AlexanderNenninger/substrait-lean/issues/1285)).

### What "verified" means

The getting-started guide and `docs/core-semantics.md` say what a verified
plan is: proved, and determined up to its profile's observation, so every
sound engine gives the one answer
([#1285](https://github.com/AlexanderNenninger/substrait-lean/issues/1285)).

### Report: one name for what a proof needs, proved NOT NULL in the output types, the engine version

API changes, with no aliases ([#1288](https://github.com/AlexanderNenninger/substrait-lean/issues/1288) API-5):

- `CheckedCondition.suggested` (a mapping of conditions per table) is now `CheckedCondition.needs`, a tuple of `Needed` like `Report.needs` and `Issue.needs`. The report JSON writes each as a whole `needed` object, as it writes `Report.needs`.
- `Issue.suggested` is removed: read `Issue.needs`. `on_inferred="silent"` is refused with a `ValueError`: write `"ignore"`.
- `Report.facts` maps each column to a `ColumnFacts` (`nullable`, `lower`, `upper`; `str()` gives the words it held before), in the report JSON too ([#704](https://github.com/AlexanderNenninger/substrait-lean/issues/704)).
- `Report.suggestions` is removed: read `c.needs` of each `c` in `report.ensures`.
- `Report.lenses` is the one name for what the result's consumer observes: it replaces `Report.observation` and `Report.equivalence`, and `Route.observation` is `Route.lenses`. A postcondition whose `reason` was `"observation"` reads `"lenses"`, and `str(report)` prints a `lenses:` line.
- Three written formats follow the name, each with a new version; files written before still read:
  - the report's JSON, format 4: `lenses` for `equivalence` (in a route too), each of `facts` an object, and each of a postcondition's `needs` a whole `needed` object;
  - the Substrait contract manifest, format 3: `lenses`, `lenses_components` and an `up_to` entry's `lenses` for the `equivalence` names;
  - the OpenLineage facet `sverify_contract`, format 2 (its schema URL ends in `/2.json`): `lenses` for `equivalence`.
  A release older than this one refuses the new formats and says to upgrade.
- `Report.warnings` is removed. It was always empty; `report.issues` with `error` false is the same list.
- `Report.not_null` is removed: `Report.output` types each column the checker proves never NULL as not nullable (`count(*)` is `!int64`), so `[c for c, t in report.output.items() if not t.nullable]` is the list ([#704](https://github.com/AlexanderNenninger/substrait-lean/issues/704)). The report JSON keeps its `not_null` list, and a report written before reads back with those columns not nullable.

A postcondition proved only with a precondition sverify inferred is no longer reported as proved under `on_inferred="error"`: its `proved` is false, its `reason` is `"needs"` and its `needs` lists the bounds its proof used. A postcondition that holds without them stays proved; `Report.facts` and `Report.output` then rest on the stated preconditions alone. sverify-dbt still marks every test of a model that needs source tests as not proved, and says which tests used a bound and which hold but leave the model able to fail ([#701](https://github.com/AlexanderNenninger/substrait-lean/issues/701)).

`Report.engine_version` is the engine version the profile of `semantics` describes (`"2.0.0"` under `semantics="duckdb"`), None under the reference; the report JSON carries it ([#710](https://github.com/AlexanderNenninger/substrait-lean/issues/710)).

### A source's change log drops what every reader has read

`StaticSource` kept every change `apply` made since it was built, and an `io.Source` the last 64 batches, in the Python process, after every node had read them. A long-running pipeline's driver memory grew with its input, beside the views' state in the engine. Each pipeline now reports the version it committed, and the log keeps only the changes some reader has not read yet. A reader that lags keeps its changes; one older than the log gets the whole table to diff, as before (#1329).

### The checker names the columns a view reads

`substrait-check --reads plan.json` prints, for each table a plan reads, the columns its output needs, or `"all"` outside the incremental fragment. Sverify proves that a stored table keeping those columns, consolidated, gives the view and its delta plans (`Rel.zeval_prune`, `Rel.incremental_sound_prune`), so incremental refresh can store less of an input ([#1329](https://github.com/AlexanderNenninger/substrait-lean/issues/1329)). The checker speaks protocol 3: a sverify older than this checker refuses it with a message to upgrade.

### Polars keeps a pipeline view's state in Parquet parts, as Spark does

On Polars, a refresh now writes the change as a new Parquet part and leaves the state's other parts where they are; the Lean merge plan adds the parts up when something reads the table or they pass a size bound (#1329, #173). A weight sum that leaves 64 bits is raised at the later read that adds the parts up, not at the refresh that caused it. Polars and Spark share one implementation of the parts (`sverify._parts`). Four inserts of a quarter of the rows each into a filter view peak at 695 MB where they peaked at 947 MB over two million rows, and at 1369 MB where they peaked at 2314 MB over eight million; a refresh of a built state costs the change, 0.1 s for 100,000 rows at either size.

### Polars keeps a pipeline view's state in Parquet files it writes and scans

On Polars, an incremental view's state is a generation of Parquet files that Polars writes and scans lazily, where it was an Arrow table in the Python process (#1329, #173). Merging a change into the state runs the merge plan on Polars. The Polars translation takes `rows="multiset"` (as `to_sql` does), which lets an aggregate emit its groups in any order: the merge of a state peaks at 651 MB where it peaked at 1078 MB for two million rows.

### Spark keeps a pipeline view's state in Parquet parts it writes and reads

On Spark, an incremental view's state is a list of Parquet parts that Spark writes and reads, where it was an Arrow table in the Python process (#1329, #173). A refresh writes the change as a new part; the Lean merge plan adds the parts up when something reads the table or they pass a size bound. The driver's peak for four inserts into a filter view is 591 MB where it was 708 MB over two million rows, and 1289 MB where it was 1849 MB over eight million; a refresh takes about 2.9 times as long as before on a local session.

### The state location takes a URI, and Spark sizes its consolidation

`SVERIFY_STATE_LOCATION` names where Polars and Spark write an incremental view's state: a directory, or a URI that the driver and every executor read and write. Spark's consolidation of a state sets its shuffle partitions for the state's size: 8.4 s at eight million rows where Spark's default of 200 partitions took 9.9 s. The interim Arrow store (`sverify._arrow_state`) is gone.

### An engine plugin brings its state store: `ProfilePlugin.store`

`ProfilePlugin.store` makes the state store an engine keeps an incremental pipeline's state in. DuckDB keeps it in a DuckDB table, Polars and Spark in Arrow tables, as before. A plugin without one runs one-shot plans only, and refreshing a node on its engine raises an error that says so, as a dialect-only plugin like `sverify-snowflake` does. `ProfilePlugin` is outside the 1.x promise ([stability.md](stability.md)), so a plugin written for 0.8.0 adds the field to keep refreshing on its engine ([#1189](https://github.com/AlexanderNenninger/substrait-lean/issues/1189), [#1359](https://github.com/AlexanderNenninger/substrait-lean/pull/1359)).

### `sverify check query.sql --schema schemas.yaml` (#1362)

A bare `.sql` file is a `check` target: one query, the types of its tables from a
YAML or JSON file (`{table: {column: type}}`), and the verdict `verify` gives with
no contract. `--dialect` and `--semantics` take `sverify.sql`'s values and defaults.
The JSON, SARIF and GitHub outputs are those of a Python file.

### `sverify check` on a `.sql` file with an unterminated string exits 2 (#1362)

A tokenizer error of the SQL parser was a traceback; it is a usage error naming the parse failure.

### `ProfilePlugin.sql`: a dialect's SQL front-end (#1362)

A plugin can read a SQL dialect: `ProfilePlugin(sql=SQLFrontEnd(read, lift))`.
`sverify.sql(dialect=)` looks the dialect up among the installed plugins (an
unknown one names those installed), and DuckDB's own lift is registered the same way.
The dialect's semantics is the engine's name, accepted only where the plugin brings
the checker's profile. A report of SQL read by a front-end other than DuckDB's names
its package and version. `PLUGIN_API` is 4: engine packages need the same release.

### Spark's written plan has one model; Polars's and Spark's soundness theorems apply to an example

`Engine.polars_sound` and `Engine.spark_sound` are each applied to one example plan that meets `Engine.GuardFreeSide` ([#1441](https://github.com/AlexanderNenninger/substrait-lean/issues/1441)). Spark's written plan is modelled by `Profile.sparkWritten` alone: the hand-written `Spark.bin` is gone, and `date_add`'s wrap at 2³¹ days is a row of `Profile.spark` under `date_range` (spark-date-range). `Rel.spark_sound` keeps its name.

### `semantics="polars"` is reported as pending

The checker does not report under Polars's own profile yet, as for Spark
([#1288](https://github.com/AlexanderNenninger/substrait-lean/issues/1288)).
`verify(semantics="polars")` now gives the reference's report with a
`ProfilePendingWarning` (`report.semantics` says `"reference"`), and the plan
reaches Polars by the `translated` route, which computes the stated `FLOOR`.
The `native` route to Polars and the `recheck` route from a DuckDB report to
Polars are refused until the checker proves under `Profile.polars`
([#271](https://github.com/AlexanderNenninger/substrait-lean/issues/271)).
Polars's observation rows now apply to Polars's tables.

### The checker's engines carry their soundness proofs

The list `substrait-check` is built over holds each engine's `Engine` value
with the proof that its run is sound (`EngineEntry`,
`engines/Sverify/Engines/Entry.lean`), so an entry whose theorem does not
state its engine's soundness no longer builds
([#1443](https://github.com/AlexanderNenninger/substrait-lean/issues/1443)).
`--realizability`'s `"theorem"` names that proof (`Engine.duckdb_sound`,
`Engine.polars_sound`, `Engine.spark_sound`), and a new `"side"` the side
condition it holds under (`Engine.NoRaiseSide`, `Engine.GuardFreeSide`). An engine package from outside
builds its checker over `builtinEntries ++ [its entry]`, copying
`SubstraitCheckExamples/DummyEngine.lean`; `EngineProfile.translationTheorem`
and `asReference` are gone, and a request under such an engine's profile is
pending like a built-in one's.

### The as-of join's cap holds for every table, counted at the run

`sv.asof_join`'s `max_pairs` used to count the pairs only when both tables were Arrow tables held by a `sverify.connect()` connection; a join over Parquet files or an engine's own tables ran with no bound. The checker now reads each as-of join off the plan and writes the count of its pairs as a plan of its own, which `Report.run` evaluates on the engine before the join, whatever the tables are. The refusal above `max_pairs`, with the same exits, now comes from the run instead of from `asof_join` ([#1447](https://github.com/AlexanderNenninger/substrait-lean/issues/1447)).

### `asof_join` refuses a join that would compare more than 10⁸ pairs of rows

`sv.asof_join` is a range join, so the pairs of rows it compares (each left
row with every right row of its `by` group) are quadratic in the rows
([#1447](https://github.com/AlexanderNenninger/substrait-lean/issues/1447)).
Where both tables are held by a `sverify.connect()` connection, it now counts
them and raises `UnsupportedError` above `max_pairs` (default 10⁸, which keeps
DuckDB's join under about 7 seconds), naming the exits: `by` columns, fewer
rows, or a larger cap (`max_pairs=None` for none).

### DuckDB runs `asof_join` as its ASOF JOIN

On DuckDB, `sverify.asof_join` without a `tolerance`, over integer, date, timestamp or string columns, runs as `ASOF [LEFT] JOIN` ([#1447](https://github.com/AlexanderNenninger/substrait-lean/issues/1447), [`duckdb-asof-join`](../engines/duckdb/facts/duckdb-asof-join.json)). It compares no pairs of rows, so the `max_pairs` cap does not apply there; the other engines and a join with a `tolerance` keep the range join and the cap. At a tie on the right DuckDB's pick may differ from the range join's: both are allowed, and the report already says `deterministic` is false for such a plan.

### Maintained double aggregates keep their exact state in the engine

A maintained `SUM`, `AVG`, `VAR`, `STDDEV`, `COVAR` or `CORR` of doubles keeps
its exact moments as integer limbs, rows of the group state that the engine
adds up with its own `SUM` (#1447). A batch no longer brings each changed row
to the driver: Python reads the limbs of the touched groups and rounds them
once, so the results are unchanged (D25, D30), on DuckDB, Polars and Spark. The state takes about half the
bytes of the decimal strings it replaces. A group with `2⁴¹` values or more,
past what the limbs hold, raises.

### Exact double aggregates fold in Arrow, whatever the values

A maintained `SUM`, `AVG`, `VAR`, `STDDEV`, `COVAR` or `CORR` of doubles used to add rows with a NaN, an infinity or a weight of 256 or more to its exact state one at a time in Python. Arrow now sums them per group like every other row, so a batch full of NaNs or of rows repeated many times folds about twice as fast, and the result is the same exact state ([#1447](https://github.com/AlexanderNenninger/substrait-lean/issues/1447)).

### The user pages of the docs name no Lean theorems

The how-to and explanation pages say what a guarantee is in plain words and link the reference pages for the Lean names, and a test checks it, along with every link and anchor of `docs/` and the old place of the engine facts ([#1448](https://github.com/AlexanderNenninger/substrait-lean/issues/1448)).

### The SQL writers print raw doubles

The DuckDB and Spark writers no longer add `+ 0.0` to float reads, scalar results and aggregates. The written plan gave `atan2((0.0 * -1.0) + 0.0, -1.0) = π` where the reference gives `-π`, and `1.0 / (x * -1.0)` gave `inf` for `-inf` under `semantics="duckdb"` (#1461). `round` and `ceil` print the proved template on DuckDB, and a stored `-0.0` now reaches the model: the plan's literal is the text `-0.0`, which the parser reads. DuckDB's own comparisons, groups, joins, window partitions and sort keys already read the zeros as one.

### The DuckDB and Spark writers print a zero class's canonical value for MIN, MAX and keys

Where the engine's pick among equal zeros depends on row order or partitioning (`MIN`, `MAX`, `QUANTILE_CONT` and `MEDIAN` of doubles on DuckDB and Spark, and a double group key or `DISTINCT` row on DuckDB), the written plan adds `+ 0.0`, so a rerun gives the same sign and the plan stays inside the reference's allowed values (D31). `sverify.testing.canonical` reads `-0.0` as `0.0` and says so in its docstring (#1461).

### A variance, covariance or correlation of an infinity reads nan_creation

A variance, standard deviation, covariance or correlation of a `+∞` or `-∞` is a NaN made by the aggregate, so `nan_creation` governs it (as for a double `SUM` or `AVG`). Under `semantics="polars"`, `"spark"` and `"duckdb"` (whose profiles all have `nan_creation = NAN`) the checker no longer bounds such a result by the statistics' properties, and any value is allowed there. The reference still raises, so a verified plan under the reference is unchanged. The evidence of a DuckDB route that reads `agg.var` or `agg.stat` goes from proved to tested for `nan_creation` ([#241](https://github.com/AlexanderNenninger/substrait-lean/issues/241) tracks the proof), and verdicts and Substrait manifests list the read ([#1469](https://github.com/AlexanderNenninger/substrait-lean/pull/1469)).

### QUANTILE_CONT of infinities reads nan_creation; Polars and Spark interpolate as LINEAR_DIFF

`quantile_cont` and `median` between a `-∞` and a `+∞` neighbour are a NaN made by the aggregate: `nan_creation` governs them, and the reference raises. Polars and Spark compute `lo + (hi − lo)·w`, which is NaN with a `-∞` lower neighbour and any greater upper one; their `quantile_interp` behaviour is now `LINEAR_DIFF` (between the neighbours, or NaN), and their quantile rows are refused under the reference route ([#1475](https://github.com/AlexanderNenninger/substrait-lean/pull/1475)).

### A Polars or Spark run no longer runs the plan on DuckDB first

A report with assumed issues (an integer `SUM` that must fit, an operation on finite doubles that must not give `±∞`) ran its plan on DuckDB before the target engine to check them, which doubled the run and made DuckDB's errors everyone's. The Polars and Spark translations check them as they run, so `Report.run` runs the plan on the target engine only, and a batch that breaks one is refused with the same `PreconditionError` (#1484).

### Reports name the black-box laws a proof trusts

`Report.black_boxes` maps each black box a plan calls (DuckDB's `entropy`,
`base64`, …) to the laws its row declares, as `sverify.black_box.Law` tuples,
and `str(report)` prints one line for each, such as `trusts: black box entropy
keeps its declared laws (non_null, at_least 0)`. The report's JSON keeps them
under `black_boxes`. If an engine's function ever breaks a declared law, the
checker refuses to print the rows instead of showing the row's sample value
([#1484](https://github.com/AlexanderNenninger/substrait-lean/issues/1484)).

### The report says which build of the checker proved it

A checker built without `check_generated` (a plain `lake build`, an editable
install, `SVERIFY_CHECKER`, a borrowed binary) holds its generated lift and
lowering proofs as `sorry`. The report's JSON gains `checker.generated_proofs`
(`true`, `false`, or `null` where the checker does not say), and `str(report)`
starts with "proved by a checker whose generated proofs are unchecked" for such
a build. The proof cache already separates the two builds by the checker's hash (#1484, [trusted base](trusted-base.md)).

### `Report.deterministic` holds up to the member of a class of doubles (D48)

`Report.deterministic` is now true when every result the reference allows is
the same up to row order and up to which member of a class of doubles it
keeps: `-0.0` or `0.0`, and which NaN (`check_class_determined_sound`). A
`GROUP BY` or `DISTINCT` key over doubles, `MIN`, `MAX` and `QUANTILE_DISC`
no longer make it false, so a refresh or a sink epoch of `SELECT region,
MAX(price) … GROUP BY region` over a double `price` runs under the default
`reproducible=`. An expression that reads a picked double and can tell `-0.0`
from `0.0`, such as `atan2`, still makes it false, and the report names the
expression.

A rerun requirement that reads the members of a class, `sv.equivalent()`
with exact doubles and exact zeros, still refuses each such pick. The
refusal names the pick and the two ways out: an observation that reads one
zero and one NaN (`floats="plan"`, the sinks' default, or
`zeros="canon"`), or a plan without the pick.

`sv.equivalent(floats="plan")` now compares `-0.0` and `0.0` as equal also
where the plan has no bound on its doubles.

### Decimal `+` and `-` raise where DuckDB's operand cast does

DuckDB casts each operand of a decimal `+` or `-` to the result type and raises there, also where the exact sum fits (`DECIMAL(38,0) + DECIMAL(38,10)` at `10^28` against `-0.0000000001`). The reference returned the value. It now checks an operand that can exceed 38 digits at the result's scale and raises, and the inferred precondition is `|a| < 10^(38 - s)` (D56, [#1484](https://github.com/AlexanderNenninger/substrait-lean/issues/1484), `duckdb-decimal-addsub-operand-cast`).

### `--delta` names the operator that has no delta rule

`substrait-check --delta` and `NotIncrementalError` said "not incrementally maintainable (left join, fetch or window)" for every plan without a delta rule, a global aggregate and `COUNT(DISTINCT …)` included. The message now lists each blocking operator with the tables under it: `no delta rule for aggregate over orders; left join over orders, customers`.

### `Report.deterministic` is a theorem

`Report.deterministic` is now `Rel.detPlan`, and when it is true every result
the reference allows is the checker's up to row order
(`check_deterministic_sound`, #1484 finding 9). Before, it checked only ties
in windows, ordered aggregates and `LIMIT`s. It now turns false in four more
places, and `tie_places` names each one:

- `MIN` or `MAX` over doubles, a group key over doubles, or a `DISTINCT` over
  doubles, where the reference keeps any member of a class (`0.0` and
  `-0.0`, the NaNs; D31);
- `QUANTILE_CONT` of doubles (the median), which may be any double between
  the two neighbours;
- an aggregate the checker has not proved a function of its values, such as
  `AVG` of integers;
- an ordered aggregate whose argument is a sort column holding doubles, since
  `0.0` and `-0.0` tie.

A `LIMIT` over an `ORDER BY` on a key stays deterministic, and so does an
ordered aggregate (`first`, `last`, `group_concat`, `mode`, `arg_min`) whose
group and order hold a key. A `LIMIT` over a clustered sort is no longer
deterministic, because the reference leaves the order of the groups open.
Over 2,394 recorded requests, 50 turn false: 22 for `MIN`/`MAX` over doubles,
17 for an `AVG` of integers, 6 for the median of doubles, 4 for a group key
over doubles and 1 for an ordered `ARRAY_AGG` over ties. None turns true. A
rerun requirement (`reproducible=`) refuses these plans. D48 then counts the
first bullet's picks as determined again, up to the member of a class
(`1484-d48-class-level.md`).

### Postconditions are proved over the transformation itself

`substrait-check --contract` builds each postcondition's plan from the
request's transformation and refuses a postcondition plan that selects from
anything else, so `check_proved_sound` speaks of the transformation the report
is about (#1484, finding 2).

This fixes a soundness hole in `Report.from_substrait`. An exported plan carries
the shims the export applied, and the postconditions' plans in the export do
not. The recheck proved the postconditions of the plan without the shims and
reported them for the exported plan. It now proves each condition over the
exported plan. An export whose condition reads another relation is refused
with an error that says to verify and export again.

An Ibis condition over a transformation that ends in a join's `select` is no
longer merged into that select by Ibis.

### The oracle of `allows_rows` has a theorem for most plans

`Rel.evalChoices_allowed` (`analysis/Sverify/Analysis/ChoicesSound.lean`) proves that a result `allows_rows` accepts is one the reference allows (`Rel.OrderAllowed`), for plans without an ordered aggregate (`FIRST`, `LAST`, `STRING_AGG`, `collect`, `MODE`). The other plans stay tested; the next changes prove them one at a time (#1484).

### The oracle of `allows_rows` groups by canonical key

`sverify.testing.lean_choices`, the oracle of `allows_rows`, grouped and deduplicated by exact equality where the reference does it up to canonical codes (D31): keys `-0.0` and `0.0`, or two NaN payloads, gave two groups, each over the whole class's rows, so an engine's single row was rejected. It groups with `distinctRows`, as `Rel.eval` does.

### The first line of a report says "proved with checks"

`str(report)` and the markdown note started with `proved` for a plan proved under assumptions that a run checks on the data (`Report.assumed`), which hid what the verdict says. The line now reads `proved with checks: 2 assumptions`. The JSON `summary` carries the same text ([#1484](https://github.com/AlexanderNenninger/substrait-lean/issues/1484)).

### An integer literal next to a TINYINT or SMALLINT column has the column's type

DuckDB types an integer literal next to a narrower integer operand as that operand when the value fits, so `tiny_col + 100` is a `TINYINT` and raises past 127. The SQL lift widened the column to `INTEGER` and would not have raised. It now follows DuckDB in arithmetic, `COALESCE`, `CASE`, `GREATEST`, `LEAST` and `NULLIF`; a literal that does not fit widens the column as before (`tiny_col + 200` is an `INTEGER`). Any other query that puts an integer literal next to a `TINYINT` or `SMALLINT` (a list literal, a `lag` default) is refused, naming `CAST(100 AS INTEGER)` ([#1484](https://github.com/AlexanderNenninger/substrait-lean/issues/1484), `duckdb-coerce-int-literal-width`).

### An integer `AVG` is a function of its values

The checker now proves that an `AVG` with an integer result (the truncated
mean) depends on its group's values only, as `SUM` and `COUNT` do
(`AggFn.orderFree`). Two results change:

- `report.deterministic` is true again for a plan whose only open place was
  an integer `AVG` ("not proved a function of its values").
- `run_sharded` runs an integer `AVG` grouped by the split key on each shard
  as it is (`linear`), where it split the mean into a `SUM` and a `COUNT`
  (`two_phase`) before.

### No runtime error on every order of the ties

The proof that a plan with no reported issue raises no runtime error now
covers every order of the ties the reference allows (`Rel.mayIssues_sound_all`,
#1484). Before, it covered one order, the reference evaluator's. An engine that
breaks a window's ties another way, as the routes for windows on Spark and
Snowflake allow, is covered too. The issues sverify reports are unchanged.

### Errors in a condition on one side of a join

The proof that a plan with no reported issue raises no runtime error now
covers a condition that an engine evaluates on one side of a join before any
pair exists, even when the other side is empty. DuckDB pushes a filter on one
side into that side, and a hash join computes a key such as `10 // a.x` on
every row of its side (#1484). Before, this case was outside the proof. The
issues sverify reports are unchanged.

### A raising constant in a lambda's body is reported under a guard too

`Expr.constIssues` read a lambda's list and not its body, so `ifelse(id > 5, xs.map(e -> e + 1 // 0), NULL)` under a precondition that no row passes was proved, where D21 counts every constant subexpression that raises as raising for the whole plan. The body is read now ([#1484](https://github.com/AlexanderNenninger/substrait-lean/issues/1484), K5 of ruling 100). No engine run raised: DuckDB has no SQL form for lambdas yet and Polars returned NULLs.

### Closed plans without doubles are proved near-safe on DuckDB, Polars and Spark

Sverify proves that a plan in which no double occurs gives, on an engine's table, only results the reference allows, where the table with the reference's choices at the options only doubles read transfers (`Rel.transfer_of_noDouble`, [#1484](https://github.com/AlexanderNenninger/substrait-lean/issues/1484)). The run plan's `near` gate now rests on that theorem: under `floats_plan` or an `approx` postcondition, a rewrite runs only where neither plan has a double or an open measure and both transfer at DuckDB, Polars and Spark. Plans the theorem does not cover keep their `run_gate` of `near`: a plan with an integer `MIN` or `MAX` (they read `list_null_order`, where every engine's table differs from the reference) or an integer `AVG` (`avg_int_result`), and a plan with an integer `BIT_AND`, `BIT_OR`, `BIT_XOR` or `QUANTILE_DISC`, which is not closed.

### `NULLIF` in SQL has the type of its first argument

DuckDB's `NULLIF(a, b)` compares in the common type of `a` and `b` and returns `a` itself. The lift typed the result as the common type, so `NULLIF(int_column, double_column)` was a double and an addition on it did not raise where DuckDB's integer addition does. Where the two types differ, the lift now writes `CASE WHEN a = b THEN NULL ELSE a END`; `NULLIF` of two values of one type is unchanged ([#1484](https://github.com/AlexanderNenninger/substrait-lean/issues/1484), `duckdb-nullif-type`).

### A function option takes its first supported preference

A plan may list several preferences for a function option, and Substrait applies
the first one the engine supports. The parser accepted an option when any
preference was supported but modelled the first listed one, so
`on_division_by_zero: ["IEEE", "NULL"]` on an integer `divide` was read as `IEEE`.
`checkOptions` now keeps the supported preferences and the parse reads the first
of them (#1484, R1).

### `Report.output` types decimal aggregates as the run returns them

`Report.output` took its types from Ibis, so a decimal `AVG` said `decimal(10, 2)` where the run returns `decimal(14, 6)`, and a decimal `SUM` said `decimal(38, 2)` where it returns `decimal(20, 2)`. The checker now reports each output column's type (`outputKinds`, from `Write.relKinds`), and `Report.output` states a decimal column's precision and scale as the checker types it, which the ODCS and OpenLineage exports and sverify-dbt's contract check read. A checker without the field leaves Ibis's types as they were ([#1484](https://github.com/AlexanderNenninger/substrait-lean/issues/1484)).

### `Report.output` states the run's integer widths

`report.output` now types an integer column as the run returns it: `int64` for a computed integer (`i8 + i8`, `abs(i8)`, `-i16`, `year(ts)`, `length(s)`), the declared width for a column passed through, and `timestamp(6)` for a timestamp. It said Ibis's widths before (`int8` for `i8 + i8`), which the run did not return. Code that read a computed column's width from `report.output` sees `int64`. A Polars run casts a passed-through narrow column back to its declared width (it returned `int64`). The contract report's `outputKinds` carries an integer's `bits`. An explicit cast gives today's width in both; writing the width it names is #1772.

### `requires` are checked on the run's own engine

`Report.run` checks a report's preconditions on the engine it runs on, as one checker-written plan per table that counts every condition, where it ran an Ibis count per condition on the table's backend. A result that is not TRUE is a violation, a condition plan that raises is a violation (`PreconditionError`, "raised on"), and a condition the engine's writer refuses refuses the run, with no fallback to Ibis. A DuckDB run by the reference's translation no longer runs the plan once beforehand for its assumed `SUM`s and operations on finite doubles: the translation checks them as it runs ([#1484](https://github.com/AlexanderNenninger/substrait-lean/issues/1484), S3 and S4). A report read back with `Report.from_substrait` now checks the preconditions the export carries before it runs, as the report `sv.verify` returned did (a row condition by its own plan, `unique` and the other table conditions as before), where it ran on data that broke them and, on Polars, without the plan's guards; a run refuses a report that holds a precondition it has no check for ([#1513](https://github.com/AlexanderNenninger/substrait-lean/issues/1513)).

### Spark refuses a decimal comparison it would round

Spark compares decimals of different scales in a common type and, where that type passes 38 digits, rounds the operand of the higher scale: `CAST(2 AS DECIMAL(38,0)) = CAST(1.5 AS DECIMAL(38,10))` is true on Spark. The Spark writer now refuses such a comparison, and `GREATEST` or `LEAST` of such a pair (the common type has `max(p₁ - s₁, p₂ - s₂) + max(s₁, s₂)` digits), naming the two types; a pair that fits 38 digits is written as before and is exact (`spark-decimal-compare-scale`, #1484).

### `to_sql` writes the rows the engine's runner writes

`to_sql`'s default for `rows` follows the engine (`"multiset"` for Spark and Snowflake, `"sequence"` for DuckDB), so a bare `to_sql(plan, "spark")` writes FETCH and windows over a named table with ties open, as a run on Spark sends them, where it refused them. `rows="sequence"` stays refused there; the message names `rows="multiset"` and the report's `deterministic` as the ways on. `Node.to_sql("spark")` of a node without a report writes what its refresh runs.

### A column no query mentions blocks nothing

A struct column the DuckDB writer has no SQL form for, a `map` column of a Delta table, a zoned timestamp or an unsigned integer failed every plan over their table, also where no query read them (`SELECT d, e, d + e FROM t`, `DeltaSource(...).pipe(agg)`). Such a column is left out of the plan when the transformation and the conditions never mention it. A query that reads it still refuses, now naming the column: `column 'm' of 'orders': type map<…> is not supported`.

### `sverify check` proves a decorated transform on its declared schemas

`@sv.transform(schemas={"orders": {"id": "int64", "amount": "int64"}})` gives a
transform its input schemas. `sverify check pipeline.py` then proves the contract
of a transform the file never applies, as `paid.verify(orders=...)` does, with no
driver script. Without `schemas` the file's `unchecked` message names the new
exit (#1485, item 10).

### Dagster and Airflow examples

`templates/orchestrators/` has a Dagster asset check and an Airflow DAG that prove a
transform's contract before they run it, tested with dagster 1.13.30 and
apache-airflow 3.4.0 ([compatibility](templates/pipelines/docs/compatibility.md), #787).

### Ranges of double arithmetic are the exact result's, rounded at the ends

The checker bounded a double `+`, `-` or `*` by the exact result widened by an error term, so `a / 8` of `a` in `[0, 8]` came out as `< 1.0000000000000009` and `amount * 3 + 1` of `amount` in `[0, 1e300)` as `≥ 0.0`. The ends are now rounded as the operation rounds them (rounding is monotone), and so is a quotient by one divisor: `a / 8`, `a * 0.125` and `(x + y) / 2` are in `[0, 1]`, `x + y` in `[0, 2]`, and `amount * 3 + 1 > 0` is proved ([#1485](https://github.com/AlexanderNenninger/substrait-lean/issues/1485), items 7 and 26). A bound with one end only (`amount >= 0`) still gives `any double`.

### Every module imports without DuckDB, and `verify` runs without it

Importing any `sverify` or `sverify_duckdb` module no longer imports `duckdb`, and `sv.verify` proves a plan, from Ibis or from SQL, in an environment that has none. What runs on DuckDB (`sv.connect("duckdb")`, table reads and sinks) raises `ImportError: this needs DuckDB: pip install 'sverify[duckdb]'`. The DuckDB engine counts as installed for running plans only where `duckdb` is. DuckDB is still a dependency of `sverify`; moving it to an extra follows (#1485, 16).

### DuckDB is an extra: `pip install 'sverify[duckdb]'`

`pip install sverify` now installs no engine and no `duckdb`: `sv.verify`, the SQL dialects and `report.to_sql` work, and everything that runs plans or holds tables raises `ImportError: this needs DuckDB: pip install 'sverify[duckdb]'` or names the extra of the engine. That makes sverify installable beside `soda-core-duckdb` (`duckdb<1.1`). Add the extra where you relied on the implicit DuckDB: `sverify[duckdb]`, or `sverify[all]`, which now includes it. `sverify-dbt` brings DuckDB itself (#1485, 16; #1288).

### First-hour stumbles

`sverify check revenue.sql` exits 2 and says to check SQL through `sv.sql` in a `.py` file or a dbt project, in place of "not a Python file" and exit 6. The internal `DOUBLE(…)` cast no longer shows around an aggregate, and the check's output no longer ends with a bare status line after the node's own verdict. A counterexample prints a date or timestamp in the output as a date or timestamp, as the input does, which also fixes sverify-dbt's `order_date = 0`. The `SUM` hint leads with the run-time check, and its example row cap is one anyone would write (#1485).

### sverify-dbt keeps an incremental model's tests out of `sverify_proved`

`sverify check` proved an incremental model's tests from its full-refresh SQL and listed them under "dbt build may skip them", so `dbt build --exclude selector:sverify_proved` dropped them even where an incremental run (the `append` strategy, or `merge` on another key) could break them (#1485). The tests of an incremental model are now skippable only for the `merge` or `delete+insert` strategy on a `unique_key` that a proved `unique` test names. Otherwise they are reported as proved for the full refresh and `dbt build` keeps running them. Proving the incremental branch is a follow-up.

### `lean_values` raises on join conditions too

`sverify.testing.lean_values` raises `LeanRaised` where the reference raises in a join or semi-join condition, on the pairs the checker's hash join tests (`substrait-check --raises`), so a raise on a pair without matching join keys can be missed; every error it raises is the reference's. A window's aggregates are not looked into: a frame may leave a row out.

### `lean_values` raises on a window's aggregates too

`sverify.testing.lean_values` raises `LeanRaised` where the reference raises in the argument or filter of a window's aggregate, on the frame of each row (`substrait-check --raises`): a row that no frame holds raises nothing.

### A message names a computed column the output drops

An overflow over a column that an earlier step computes and the output never keeps
reads `amount * 2 * 3 + 1`, where it printed Lean's `(($1 * 3) + 1)`.

### Clearer messages: names, vacuous requires, suggestions

An overflow after an aggregate names the measure (`sum(amount) * 2 + 1`) where it
printed Lean's `($1 * 2) + 1`. `sverify check --diff` prints the report's other
fixes (a row cap for an unbounded `SUM`) where no precondition helps, in place of
"No preconditions to add". A report hints at `requires` that no row can meet, such
as `amount > 5` with `amount < 3`, which made every `ensures` hold with nothing to
check. A misspelt column in `requires` or in SQL suggests the closest column.

### A clear message where no wheel exists

PyPI carries wheels for Linux (x86_64, aarch64) and macOS on Apple silicon. On Windows and Intel macOS, `pip install sverify` used to fall back to the sdist, which needs elan and a full `lake build`. The sdist's build now stops at once and names the platforms with a wheel, WSL2 or a container as the way out, and `SVERIFY_BUILD_FROM_SOURCE=1` for building from source (#1485).

### One-sided bounds through a double difference and quotient

A double difference keeps its lower end where the minuend has a finite lower end and the subtrahend a finite range (`amount - 1` with `amount >= 0` is "a double ≥ -1.0"), and a quotient of a non-negative dividend by a divisor with a positive lower end is at least `0.0`, each with one end only (#1485 items 7 and 26). The upper end of such a quotient is not kept: the divisor may be NaN, which is above every bound.

### An overlapping refresh that loses the commit race reports "already committed"

When two refreshes of one sink overlap and the other commits the same state first, the slower refresh returns that state as already committed instead of raising `ConcurrentWriteError`. If the sink holds a different state, the error stays (#1485).

### A sink records the engine, its version, the release and the profile that wrote a state

A sink's contract record gains optional fields `engine`, `engine_version`, `sverify`, `profile` and, for an engine that comes from another package than sverify, `package` (`name==version`). Records written before them read as unknown and resume as before; the record's format stays 2. A restarted job that finds another engine or engine version than the record names says so in `started` (`engine duckdb → polars`): a view that is recomputed and diffed resumes, a view maintained from its state resumes where its report proves the plan determined (every engine then holds the same rows), and is recomputed once where the plan leaves a value open. A changed release alone is in `StageRefresh.record_changes` only. The profile a plan was verified under (`semantics=`) is a component of the plan's digest, left out for the reference, so a sink written under another profile recomputes once, and the refresh names both profiles; digests of reference plans are unchanged ([#1485](https://github.com/AlexanderNenninger/substrait-lean/issues/1485)).

### A refresh logs each node and each commit

A refresh writes one INFO line per node and one per commit to the `sverify` logger, in the words of `Refresh.summary()` ("paid: committed merge v5: +2 −0", or "already committed" where an overlapping refresh had committed the same state), so an orchestrator's task log shows what ran without printing the summary (#1485 item 25).

### Reports name the transform's parameter

When the result of one contracted transformation feeds another, the downstream report says `requires orders: …`, the name in its own `requires`, in place of the name of the upstream transformation that feeds it (`requires latest: …`). The same holds for the "needs" text (#1485).

### `print(report)` is the contract in plain words

`str(report)` now says what holds, what each run checks on the data and what is not proved, in the words `sverify check` uses (table names are the transform's parameters). The full text, with the semantics, the evidence for each engine, the routes and the observation, is `report.details()`, which `sverify check --full` prints (#1485).

### The sdist carries the file the Lean statements read

The sdist now includes `tests/contracts/int_division.json`, which `SubstraitLean/Statements.lean` reads, so the wheel built from it compiles again. `tests/test_sdist_inputs.py` checks that every `include_str` path in the Lean sources is in the sdist (#1485).

### `DeltaSource(uri, schema=...)` and `IcebergSource(catalog, id, schema=...)`

With a declared schema, building a node and `sverify check` prove a transform without opening the table: no lake credentials or network on a pull request, and no failure for a table that does not exist yet. Every refresh reads the table's schema and raises `SchemaError` naming the differences when it is not the declared one (#1485, 18).

### SQLGlot from 30.8, beside SQLMesh

`sverify` requires `sqlglot>=30.8.0,<30.18` in place of `~=30.17.0`. The lift's tests pass on every release from 30.8, the one SQLMesh 0.235 and later pin, so `pip install sverify sqlmesh` resolves to a current SQLMesh in place of falling back to 0.4.1 (#1485).

### The plan digest a sink records is stable across releases

A sink's contract records a digest of the plan that wrote it, and a refresh resumes from the sink only when the plan's digest is the same. The digest used to be the sha256 of the plan's text, which lists every function the writer knows, so each release that added or dropped a function changed it and the first refresh after an upgrade rewrote every sink in full. The digest is now the sha256 of the plan with that list left out and each function reference replaced by the function's name: the same plan gives the same digest in 0.7.0 and 0.8.0, which the critique's run showed ([#1485](https://github.com/AlexanderNenninger/substrait-lean/issues/1485), finding 24). This release recomputes sinks once, as it changes the digest; the ODCS and OpenLineage exports record the new digest too. A release that changes the canonical form, or what a plan means, says so in its changelog. The digest also hashes in a record of the changes that make an unchanged plan compute another result (`MEANING_CHANGES`): a decision that changes a value of the reference or narrows what it allows, and the fix of a wrong result of a lowering. A sink written before one is recomputed, and the refresh says which change did it; a decision that only opens a choice leaves the digest alone, and each decision after D49 says which it is (`Recomputes sinks: yes` or `no`).

### `verify` holds schemas, not a DuckDB connection

`sv.verify` builds its plans over unbound Ibis tables and the lift reads the input schemas directly, so a verification no longer starts a DuckDB database and uses about 30 % less memory. Results are unchanged. This is the first step of moving DuckDB to an extra (#1485, 16).

### Polars raises where its variance of finite values is NaN

Over finite values, Polars's ungrouped `var` can come back NaN where the reference gives a value (`[1e308] * 100000` gives NaN against the reference's 0.0). The written plan now raises `VarianceNaN`, with or without guards, and the message of the infinity raise names the algorithm's intermediate steps too ([#1486](https://github.com/AlexanderNenninger/substrait-lean/issues/1486)).

### The statistical aggregates' model says what it knows outside `Stat.fits`

`StatProps` (the model of Welford's and the generic algorithms) asked for the reference's own value for finite values past 2³² rows or 2³⁹⁸ in magnitude, which DuckDB and Polars do not give (`var_pop([1e150, 3e150])` differs in the last digits). Those inputs are now open, any double; NaN and infinities keep the reference's value. No verdict changes: the route already reports such columns unproved ([#1486](https://github.com/AlexanderNenninger/substrait-lean/issues/1486), D30).

### A `VALUES` row that raises or misses its type is refused

The parser evaluated each row of a `virtualTable` when it read the plan, so an overflow or a division by zero in a computed row never reached the safety analysis, and it never compared a cell or an integer literal with its declared type, so `--write` could emit a plan no consumer accepts. A field that is not a literal is now refused (as the SQL lift refuses `VALUES` of computed values), a cell must fit its column's type (`Parse.literalFits`), and an `i8`, `i16`, `i32` or `i64` literal must fit its width ([#1491](https://github.com/AlexanderNenninger/substrait-lean/issues/1491)).

`right(s, n)` for `n = -2**63` no longer lifts to an `i64` literal one past the type's range (`1 - n`); the offset is capped at the largest one DuckDB's `substring` takes, so the query stays checkable, which the width check on literals would otherwise have turned into a refusal.

### Strings and booleans can be ordered on DuckDB and Polars

A verified plan that compares strings or booleans with `<`, `BETWEEN`, `GREATEST` or `LEAST` now runs on
DuckDB and Polars, in the model's order: code point for strings, `FALSE < TRUE` for booleans. Before, `verify`
proved such a plan and both translators refused to run it (#1492).

### Decimal comparisons across scales and wide decimal averages no longer overflow DuckDB

A comparison of decimals of different scales was proved but raised on DuckDB, which casts both sides to one `DECIMAL(38, s)` and fails where a value does not fit (#1498). The DuckDB writer now compares the unscaled integers, with the scale gap's floor and remainder, so no cast can fail. A decimal `AVG` over `DECIMAL(p, s)` with `p` above 34 is refused (its `DECIMAL(p + 4, s + 4)` result does not fit 38 digits and the model had no overflow check for it), and the writer's quotient for the rest no longer multiplies the sum past 38 digits (#1497).

### A decimal quotient is checked against its declared type

`sverify_decimal_div` reads as an unchecked decimal only where its declared `DECIMAL(p, s)` follows from its operands: the numerator's precision plus the upscale, or, for the `SUM` and `COUNT` of one argument, the summed argument's precision plus the upscale. Elsewhere it reads as the checked decimal, so `verify` reports an overflow where the quotient can have more digits ([#1497](https://github.com/AlexanderNenninger/substrait-lean/issues/1497)).

### The trust in an incremental view's maintenance plans is stated

The checker parses and writes the plans that maintain an incremental view (state, contributions, merge, finish) and does not contract-check them, so a view's report is its batch query's and a refresh can raise where the report lists no issue; it then applies nothing. `docs/trusted-base.md` and the `_linear.py` docstring say so, and a test keeps a decimal `AVG` at `DECIMAL(34, 2)` with values of ±(10^34 − 1)·10^-2 equal to the batch `AVG` on DuckDB and Polars ([#1497](https://github.com/AlexanderNenninger/substrait-lean/issues/1497)).

### The refusal of a wide decimal `AVG` names the way through

`AVG` of a decimal over 34 digits stays refused, since its `DECIMAL(p + 4, s + 4)` result must fit 38 digits ([#1497](https://github.com/AlexanderNenninger/substrait-lean/issues/1497)). The message now says to cast the argument to `DECIMAL(34, s)` or narrower first, which verifies (the cast's overflow becomes an inferred bound) and runs to the exact mean, and `docs/reference-semantics.md` states both limits, precision and scale.

### `replace` with an empty pattern returns the string unchanged

The model's `replace` put the replacement around every character, as Polars
does, and DuckDB returns the string unchanged, so a plan verified with an empty
constant pattern ran on Polars with another answer than the SQL gave on DuckDB.
The reference now gives DuckDB's value: `replace(s, '', r)` is `s`, and NULL for
a NULL `r`. Both frontends accept the empty pattern, and the SQL writers and the
Polars engine fold it to `s`, so every route gives the same answer
([#1508](https://github.com/AlexanderNenninger/substrait-lean/issues/1508)).

### SQL `NTILE(k)` is proved

The SQL lift wrote `NTILE` as arithmetic over `ROW_NUMBER` and `COUNT`, whose
product was reported as a possible overflow that no precondition could rule
out, so no SQL plan with `NTILE` was proved. It now writes the model's `ntile`
window function, the SQL standard's buckets, as the Ibis producer does
([#1509](https://github.com/AlexanderNenninger/substrait-lean/issues/1509)).

### The state store matches double keys as `GROUP BY` does

An incremental refresh of a view grouped by, or `DISTINCT` over, a double column crashed with `ArrowInvalid: Cannot yet unify dictionaries with nulls` when a NaN key and a NULL key met, and kept `0.0` and `-0.0` apart, so a refresh after an append of `-0.0` gave a count of 1 where a recompute gives 2 (#1511). The store now encodes the combined key column once, with one zero and one NaN on its copy of the key (the stored values stay raw, D31), and NULL as its own key.

Sharded evaluation's split-key and `unique` checks compare doubles the same way (#1519): `0.0` on one shard and `-0.0` on another is now a split key `check_keys` refuses, where the sharded result had two groups for one.

### `QUANTILE_DISC` of doubles may return any zero or NaN of its class (D45)

The reference now treats `QUANTILE_DISC` as it treats `MIN` and `MAX` (D31).
Where the selected value is a zero or a NaN, any member of its class in the
group, or the class's canonical value, is allowed (`AggFn.Picks`). DuckDB
returns `-0.0` or `+0.0` by row order and thread count, and both are now
results the reference allows. No verdict changes.

### A window's `MIN`, `MAX` and `QUANTILE_DISC` of doubles may return any zero or NaN of its class (D45)

D45 now covers windows. Over a frame, `MIN`, `MAX` and `QUANTILE_DISC` allow
any member of the selected value's class among the frame's values, or the
class's canonical value, as they do in a group. DuckDB's windowed `MIN` and
`MAX` return either zero by row order (`duckdb-minmax-zero-sign`), and both
are now results the reference allows.

One verdict changes: a plan with a windowed `MIN`, `MAX` or `QUANTILE_DISC`
over an argument that may be a double loses its determinism certificate
(`report.deterministic` is false), and the report names the window function
("keeps any member of a class of doubles"). Over arguments without doubles
nothing changes.

### `asof_join` keeps every left row

`sv.asof_join` dropped all but one of the left rows that share their `by` and
`on` values (and the rows with a NULL `on`), and the plan was proved. The
ranking is now per left row, numbered first, so each row keeps its match and
the output has one row per left row. `unique(by, on)` of the output is no
longer proved: it was true only because rows were dropped. The `key=` parameter,
which named the columns that identified left rows, is gone
([#1517](https://github.com/AlexanderNenninger/substrait-lean/issues/1517)).

### Polars and Spark quantiles: LINEAR_DIFF reads the engine's double position

Polars and Spark compute the quantile position `(n − 1)·q` in doubles, so at some positions that are whole in exact arithmetic they interpolate toward the next value. Their `quantile_interp` behaviour `LINEAR_DIFF` now takes the neighbours of that double position, so it states what the two engines compute. The reference stays at the exact position ([#1527](https://github.com/AlexanderNenninger/substrait-lean/pull/1527)).

### `run` and incremental views count the NULLs of a table the engine reads where it is

The check of `Report.run` and of an incremental view's first load counted a NULL in a non-null column only on an Arrow table. A `Resident` table or a `Scan` of files now gets the same count, on the engine, beside the range check of its integer columns: a NULL in a column the plan reads as non-null is refused, naming the column ([#1540](https://github.com/AlexanderNenninger/substrait-lean/issues/1540)).

### `Report.run` checks the data against the schema the plan was verified for

`Report.run` compares each table it reads with the plan's `baseSchema` and refuses a mismatch before an engine reads a row, on every engine, naming the table and the column: a missing column, a type the reader would change (a double in a `BIGINT` column, a decimal or a string in an integer one), a NULL in a column the plan reads as non-null (counted on the data, since `con.put` tables are nullable by default), and an integer outside its declared type's range when the table's physical type is wider (an `int64` column read as `int32`; the engine counts the values outside, once, as a precondition). Narrower integers, `float32` in a double column and a nullable column without NULLs still run. Strings of any Arrow width count as one type. Before, `Report.run` checked none of this and only Polars's reader refused a changed type, so a run on drifted data returned rows that broke a postcondition the report calls proved ([#1540](https://github.com/AlexanderNenninger/substrait-lean/issues/1540)).

### The schema check covers pipelines, incremental views and `run_sharded`

The check `Report.run` makes on its tables (types, NULLs in a non-null column, integers outside their declared width) now also runs where a plan reads tables outside a report: `run_sharded` refuses a shard or broadcast table that differs from the plan's schema (`ValueError`), and an incremental view checks its tables when it is built and the rows each batch inserts (`PreconditionError`). On an Arrow table the width check is one native pass over the column's minimum and maximum instead of a counting plan on the engine: 5 million rows take 0.8 ms where the plan took 95 ms ([#1540](https://github.com/AlexanderNenninger/substrait-lean/issues/1540)).

### A redelivered duplicate no longer takes a published row out of the sink

With `on_violation="quarantine"` and a `unique` key, an exact copy of a row the node already holds sent both copies to quarantine and deleted the published row. Rows identical in every column now count once: the kept row stays and the extra copy is set aside. Copies that disagree on some column still go to quarantine together ([#1547](https://github.com/AlexanderNenninger/substrait-lean/issues/1547)).

### Engine packages check their sverify

`sverify-duckdb`, `sverify-polars` and `sverify-spark` check at import that the installed `sverify` speaks their plugin interface, and otherwise fail with one `ImportError` that says to install both from the same release, in place of a `TypeError` from deep inside sverify (#1585). `sverify check` no longer prints a second traceback when `sverify.errors` itself fails to import; it exits 8 with the message.

### sverify-dbt first run

A seed without `column_types` is checked once `dbt seed` and `dbt docs generate` have given it types, and is refused with that instruction before (#1586). The refusal for a relation without types now reads "ref('x') has no column types: …", and `sverify-dbt suggest` says when it read nothing because every model was refused. A plain `dbt compile` after `dbt run` renders an incremental model's `{{ this }}` branch; sverify-dbt now says so and asks for `dbt compile --full-refresh`.

### Quarantine report: published rows a disagreeing duplicate took out

`QuarantineReport` gains `retracted`: of the rows a refresh quarantined, how many the node had already published, because a new row repeated their key with other values. The report line says "N already published", and the refresh JSON has a `retracted` field per source ([#1593](https://github.com/AlexanderNenninger/substrait-lean/issues/1593)).

### `VAR_*`, `STDDEV_*` and `COVAR_*` read `float_overflow`

The function groups `agg.var` and `agg.stat` now list `float_overflow`, as
`agg.fsum` does, so each engine's table states what it gives where a
variance or covariance of finite doubles overflows: `+inf` on DuckDB, Polars
and Spark (their facts' new probes,
[#1601](https://github.com/AlexanderNenninger/substrait-lean/issues/1601)). The
reference already raises there (`AggFn.infAgg`); a `#guard` in
`Infer.lean` now ties the two lists. Results are unchanged.

### Main carries a development version

A build from main is versioned `<next minor>.0.dev0` (now `0.9.0.dev0`), so it cannot be mistaken for the release on PyPI, and an `==` pin no longer matches across the two. `python/scripts/set_version.py` sets the nine places that carry the version; the release skill uses it for the bump and to reopen main after a release (#1606).

### DuckDB's integer mean depends on the plan's shape and the platform

DuckDB rewrites an ungrouped `avg` of integers to `SUM / COUNT`, which gives the model's value. A grouped or window `avg` keeps the native finalize, which on x86-64 Linux divides in 80 bits and rounds again, so its last bit can differ from the model's. The negative-sum cast of `HUGEINT` to `DOUBLE` rounds twice on every platform. The probes `avg_int.py` and `avg_int_shapes.py` count both, and the fact `duckdb-avg-int` records them
([#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608)).

### A repeated guarded double operation is computed once

The guards of a double operation repeated the operation's SQL, and nested operations multiplied
it: `(x * x + x) / y` wrote 579,251 characters. A projection of double arithmetic
(no branch or short-circuit, so every part is evaluated on every row anyway) now computes
each such operation once, in a layer below it. The same query writes 3,528 characters and
runs in 0.011 s on 3 million rows in DuckDB, against 0.657 s
([#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608)).

### The refusal of `CAST(DOUBLE AS BIGINT)` no longer advises `round()` first

Under `semantics="duckdb"` the lift refuses `CAST(x AS BIGINT)` of a double, since DuckDB
rounds half to even and the model's cast truncates. The message advised `round()` first,
but the lift refuses that composition too. It now says to use `semantics='reference'`
([#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608)).

### Guards that a constant decides are not written

A literal operand decides checks that the written SQL used to spell out: `x / 2.0`
no longer carries the division-by-zero, infinity-over-infinity and overflow
`CASE`s (2680 characters become 244), and `n // 10` drops the sign tests of the
floor division and the zero check that never held (1390 become 438). A check
stays where a constant can still make it fire (`x / 0.5` can overflow)
([#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608)).

### `COUNT(DISTINCT x)` is written natively

The written SQL counts the distinct values of a non-double column with the
engine's own `COUNT(DISTINCT x)`, not a `ROW_NUMBER` over the group and the
value ([#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608)).
On 5 million rows it takes 0.08 s, down from 0.30 s.

### A row cap bounds a `COUNT`

With `sv.max_rows(n)` on its input, a `COUNT` is proved to be at most `n`, as an
integer `SUM` already was. A query that multiplies or adds a count now proves
its result fits `BIGINT` from a bound on the column and a row cap. This covers
the exact exit of a threshold computed from the data, `x * COUNT(y) > SUM(y)`,
which the refusal of `x > (SELECT AVG(y) …)` names ([#1608]). Without a cap the
product still has an `overflow` error.

[#1608]: https://github.com/AlexanderNenninger/substrait-lean/issues/1608

### Shorter, faster range checks in written date SQL

The SQL Sverify writes for `date_trunc` of a date and for a date plus a constant number of days now checks the reference's date range once, on the input: a truncation stays in range, and a constant shift moves the range. On DuckDB, `date_trunc('month', day)` over 5 million rows runs 2.4× faster (0.085 to 0.035 s), and `day + INTERVAL 7 DAY` matches the hand-written query. The results and the errors are the same ([#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608)).

### Date and time operations compute their operand once

The range guards of a date or timestamp operation (`day + INTERVAL 7 DAY`,
`date_trunc('month', day)`, `date_part`) repeated the operand's SQL, and the
`DATE` as `TIMESTAMP` guard nested them. A projection of date and time
operations over columns now computes each operand once in a layer below it:
`day + INTERVAL 7 DAY` writes 1,326 characters instead of 3,227 and
`date_trunc('month', day)` 1,366 instead of 3,387, and on 10 million days in DuckDB they run in 0.08 s
instead of 0.12 s and 0.41 s instead of 0.69 s
([#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608)).

### A mean of a bounded integer column is exact

A double `SUM` or `AVG` of an integer column whose values are at most `M` in
magnitude, over at most `N` rows with `N · max(M, 1) ≤ 2^52`, is now exact on
every engine: every summation order adds such integers exactly, and a mean
divides once, as the reference does. Its column reports no tolerance, so a
threshold on it, such as `qty > (SELECT AVG(qty) FROM orders)` with a bound on
`qty` and `sv.max_rows`, lowers instead of being refused ([#1608]). D35 is
amended for the summation orders Sverify takes on trust (DuckDB's constant
runs, Polars's in-memory Kahan sum), with each engine's tests as evidence.

[#1608]: https://github.com/AlexanderNenninger/substrait-lean/issues/1608

### The written SQL leaves ties open, as the reference does

Under the default observation (`rows="multiset"`), `report.to_sql` and
`node.to_sql` no longer number rows by `rowid` to break ties as Lean's list
order does. A sort, a `LIMIT` and a window below it use the sort keys alone;
the result is ordered only where the plan's last sort orders it. Plans with
open ties no longer return `Rel.eval`'s rows on every run unless the report is
`reproducible` or `rows="sequence"` asks for them. On 3 million rows in
DuckDB the survey's window queries run 1.8 to 2.1x faster
([#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608)).

### `suggested_requires` states the bound a hint names

A refusal that proves once a bound is stated now puts that bound in
`report.suggested_requires`: `_.total.between(-1e300, 1e300)` for a `SUM` or
`AVG` of a double (also behind a join or a CTE) and the integer bounds of a
`LAG` overflow. `requires=report.suggested_requires` proves them
([#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608)).

### The threshold refusal names the exit for a mean

`a filter, grouping key or sort on a double may keep other rows` now says what to do for each kind of threshold: a constant takes a
precondition that keeps the values away from it, and a threshold computed from the data
(`qty > (SELECT AVG(qty) …)`) takes exact columns, for a mean of integers `x * COUNT(y) > SUM(y)`,
which is the exact mean's comparison and another query than the rounded one
([#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608)).

### `ORDER BY ... LIMIT n` is written as a top-N

The written SQL sorts and limits in one SELECT, which DuckDB runs as a Top N,
and numbers only the rows that stay. It no longer numbers the whole table
first: on 5 million rows `ORDER BY total DESC, id LIMIT 10` takes 0.015 s,
down from 0.455 s
([#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608)).

### A grouped double `SUM` or `AVG` runs faster on DuckDB

Sverify checks a double `SUM` or `AVG` for both infinities among its values and for finite values that overflow. On DuckDB it now runs those checks only for the groups whose sum is not finite, in a second stage joined back on the keys (#1608, #1787). On 10 million rows the written query takes 0.11 s where it took 0.37 s, and 0.23 s where it took 0.46 s behind a join; with every group infinite it takes the same time as before.

A finite sum has finite values. Lean proves this for sums added in any tree or in sequence (`SumOrder.isFinCode`). For DuckDB's constant runs and Polars's compensated sum it is a probed engine fact (`duckdb-sum-double`, `polars-sum-float`). The two-stage SQL is tested against the one-stage SQL (`tests/test_two_stage_sums.py`). The group keys stay as written; doubles as keys, window sums and the other engines keep one stage.

### Tied windows, `first` and `string_agg` take their keys alone

Under `rows="multiset"` a window node with two or more functions that read
how ties are ordered numbers its rows once, so every function sees one
arrangement (`Rel.Allowed`'s). `first`, `last`, `string_agg` and `collect` sort
by their own keys, without the row ordinal. Spark and Snowflake write plans with
tied windows and `LIMIT`s that they refused, and `rows="sequence"` is the only
observation they still refuse. Where an engine's runner leaves ties open (`ProfilePlugin.rows`, Spark and
Snowflake), a margin check above a `LIMIT` or a window that reads the order of
ties is refused before the run, since the check and the run would each pick
their own rows; `reproducible=`, a total sort key or `on_inferred="warn"` lift
it. DuckDB writes both statements with the row ordinal and is not affected
([#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608)).

### `CAST(round(x) AS BIGINT)` of a double lifts from DuckDB SQL

Under `semantics="duckdb"`, `sv.sql` now lifts `CAST(round(x) AS BIGINT)`,
and the same with `floor` and `ceil`, where `x` is a `DOUBLE`. Sverify proves
the lifted plan computes what DuckDB does: the rounded value is integral, so
DuckDB's half-to-even cast and the model's truncating cast agree, and NaN,
±∞ and values past 2⁶³ raise in both. A bare `CAST(x AS BIGINT)` of a double
and casts to narrower integer types stay refused; the bare cast's refusal
names the rounded casts that lift
([#1655](https://github.com/AlexanderNenninger/substrait-lean/issues/1655)).

### A deep `AND`/`OR` nest in a filter or projection checks in time linear in its depth

Beyond the top three levels, a filter's `AND` and `OR` chains are now bound as
guarded columns below the filter, one projection per operand that may raise,
each operand written once (D50-d,
[#1719](https://github.com/AlexanderNenninger/substrait-lean/issues/1719)).
The same holds for a projection's expressions. The plan keeps the lift's rows
and raises where it raises (`Rel.guardedFilter_eval`, `Rel.guardedFilter_raises`,
and the projection's), and a guard below the third level is proved where the
analysis already reads it, in the level's `CASE` condition. Elsewhere
(aggregates, join conditions, lambdas) the levels below the third stay eager,
as before.

On Spark 4.3, Spark's parser refuses the SQL sverify writes for an alternating
nest 80 levels deep (299 KB) and nothing runs; 70 levels (231 KB) parse and run
in 16 to 31 s, most of it in Spark's optimizer (measured on homelab,
[#2030](https://github.com/AlexanderNenninger/substrait-lean/pull/2030#issuecomment-7056408687),
[phases](https://github.com/AlexanderNenninger/substrait-lean/pull/2030#issuecomment-7057113974)).
Sverify sets no depth limit of its own.

### UTC instants: the conversion with a naive timestamp, and instant literals

A timestamp with the time zone UTC (an instant, [D53](decisions.md#d53-a-timestamp-with-the-time-zone-utc-is-an-instant)) can now be converted to and from a naive timestamp at UTC, which keeps the microseconds: `x AT TIME ZONE 'UTC'` in SQL, the cast between `timestamp('UTC')` and `timestamp` in Ibis. A literal with an explicit offset is an instant (`TIMESTAMPTZ '2024-01-01 12:00:00+02'`, a timezone-aware Python `datetime`), so a filter by an instant, `IN` over instants and `COALESCE` with one run on DuckDB and Polars, under any session or host zone, and a Delta filter on an instant skips the files its naive twin skips. A literal without an offset, DuckDB's `CAST` between the two kinds, and a comparison, `IN`, `COALESCE`, `CASE` or set operation that mixes an instant with a naive timestamp are refused and name [#1725](https://github.com/AlexanderNenninger/substrait-lean/issues/1725), because DuckDB reads them in the session's zone. Calendar functions of an instant stay refused. `UnFn.atUtc` is new in the core, so the DuckDB lowering is regenerated.

### A UTC-zoned timestamp is read as an instant

A Delta `timestamp` column (Arrow `timestamp[us, tz=UTC]`) is no longer refused. It is an instant, its own kind ([D53](decisions.md#d53-a-timestamp-with-the-time-zone-utc-is-an-instant)): compared with another instant, ordered, grouped, joined on, aggregated with `MIN`, `MAX` and `COUNT`, and written back as an instant (Delta `timestamp`) on DuckDB and Polars, whatever the session or host time zone. Calendar functions, interval arithmetic, casts, a naive timestamp in the same comparison, literals and zones other than UTC are refused and name [#1725](https://github.com/AlexanderNenninger/substrait-lean/issues/1725); Spark and Snowflake refuse the kind until they have a map. The conversion to a naive timestamp and instant literals are the next step of the issue.

### DuckDB reads partitioned and column-mapped Delta tables, and Delta tables on S3, where they are

A Delta table's partition values come from its log, and its column mapping (by name or by id) is followed, so DuckDB scans these tables without loading them into Python (#173). Delta tables on S3 are read through DuckDB's `httpfs` with a temporary secret made from the `Storage`; with no explicit key the scan needs DuckDB's `aws` extension, and without it the table reads through Arrow as before.

Also fixed: the Arrow route returned NULL for every column of a column-mapped Delta table, because delta-rs's Arrow reader ignores the mapping. It now reads those tables through delta-rs's DataFusion reader, and their file statistics reach the logical columns.

### DuckDB reads renamed Iceberg columns and equality deletes natively

An Iceberg table's Parquet files are read by field id, so a column renamed since a file was written is found without passing the table through Python. Equality deletes (which pyiceberg cannot read) apply to the data files written before them, NULL matching NULL, for local Parquet files of tables without partition fields ([#173](https://github.com/AlexanderNenninger/substrait-lean/issues/173)).

### Polars reads partitioned and column-mapped Delta tables from their files

A Delta table with partition columns or column mapping (by name or by id) on Polars is scanned lazily on its streaming engine, as on DuckDB, instead of reaching Polars as an Arrow copy: the partition values from the log are joined on the file path and the files are read by their physical names ([#173](https://github.com/AlexanderNenninger/substrait-lean/issues/173)).

### Polars reads Delta and Iceberg tables from their files

A pipeline on Polars holds a local Delta or Iceberg source as the Parquet files of its version, and Polars scans them lazily on its streaming engine instead of receiving an Arrow copy of the table. Deletion vectors, position and equality deletes and renamed Iceberg columns are applied as on DuckDB, and a file column whose type does not widen to the table's raises ([#173](https://github.com/AlexanderNenninger/substrait-lean/issues/173)).

### Internal: a Parquet scan is plain data, and DuckDB's reader of it lives in `sverify_duckdb`

`sverify._scan.Scan` no longer holds SQL: `sverify_duckdb.scan` reads a scan (`attach_scan`, `read_scan`), as the Polars and Spark plugins will read it (#173). `Scan.to_arrow()` stays the reference reader. No behaviour changes.

### Spark reads Delta and Iceberg tables from their files

A plan run on Spark reads a local Delta or Iceberg source as the Parquet files of its version, with the session's own reader, instead of receiving an Arrow copy of the table through `createDataFrame`. Deletion vectors, position and equality deletes and renamed Iceberg columns are applied as on DuckDB and Polars, and classic and Spark Connect sessions both work ([#173](https://github.com/AlexanderNenninger/substrait-lean/issues/173)).

### A decision on DuckDB's integer `AVG` is refused where DuckDB may take it the other way

Under `semantics="duckdb"`, DuckDB's own `avg` of integers returns a double
within a band of the mean Sverify verifies
([#1735](https://github.com/AlexanderNenninger/substrait-lean/issues/1735)).
The lift marks that mean (D52), and a plan that reads it is proved only where
every filter, sort, `DISTINCT`, join condition, grouping key, postcondition and
key that reads the mean has one outcome over the band, and every output column
that reads it has a bound in `Report.epsilon`. Elsewhere the report holds a
`source_threshold` error and its verdict is `unproved`, so `to_sql`, `run`, the
SQL-file CLI and sverify-dbt refuse it. The way out is a precondition that keeps
the mean away from the threshold, or exact columns: `SUM(y) > c * COUNT(y)` for
an integer `c`.

### GROUP BY ALL over a FROM-first query names itself

`FROM t GROUP BY ALL` (DuckDB's FROM-first form, which selects `*`) is refused with "GROUP BY ALL over `*` ... name the columns in a SELECT" instead of "`*` is not supported yet" (#176).

### A Polars connection needs no DuckDB

`sv.connect("polars")` holds its tables as Arrow and runs with no `duckdb` installed (#1764), and the `polars` extra no longer brings `sverify[duckdb]`. Without DuckDB, an Ibis expression bound to such a connection (`con.table(name)`) does not execute through Ibis: it names the engine to run on (`Report.run(con, "polars")`). With DuckDB installed it executes there as before. Spark does not hold tables (a connection runs on DuckDB or Polars), so the `spark` extra keeps `sverify[duckdb]`.

### Table conditions are counted by the engine that runs their plan

`unique`, `references`, `rows_per`, `max_rows` and `arrives_within` were counted by executing an Ibis expression on the connection's own backend (DuckDB). Each is now an Ibis relation that the checker's plan carries, run by the engine the check runs on, with the reference's meaning; a NULL key is one key in `unique` and `rows_per`, a NULL foreign key breaks nothing in `references`, on DuckDB, Polars and Spark. All the table conditions of one table run as one plan. A condition the engine's writer refuses refuses the check (#1764).

### An integer cast gives the type it names

`t.a.cast("int32")` is an `int32` in `Report.output` and in the run, on every
engine, and so is a widening cast such as `t.b.cast("int64")` of an `int16`
column. Both were `int64` and `int16` before
([#1772](https://github.com/AlexanderNenninger/substrait-lean/issues/1772), ruling 114).

### Every refusal of the Ibis producer names its construct

Each refusal of the Ibis frontend sets `UnsupportedError.construct`: `"function <name>"` for a function, otherwise SQL keywords in upper case (`"LAMBDA"`, `"FRAME"`, `"INTERVAL"`, `"JOIN"`). A tool can group refusals by it without reading the message, whose text is unchanged ([#700](https://github.com/AlexanderNenninger/substrait-lean/issues/700), [#1786](https://github.com/AlexanderNenninger/substrait-lean/pull/1786)).

### Precondition checks count in Arrow

A run that checks its preconditions on an engine counted each condition's failing rows in a Python loop over every row. It now counts them with Arrow's compute kernels. On the catalogue's `fin-vwap` at 10⁶ rows, the preconditions take 10 ms where they took 121, and the checked run on DuckDB 98 ms where it took 212 (#1787).

### No overflow assumed for a division by a decimal

A double divided by a decimal converted to a double, such as `price / CAST(quantity AS DOUBLE)` with a decimal quantity, no longer assumes an overflow to `±inf` where the dividend is bounded. A zero divisor raises division by zero first. Any other decimal at scale `s` is at least `10⁻ˢ` in size, so the quotient stays within the dividend's bound over that divisor (`decQuotFinite_sound`, #1787).

### No overflow check on a division by a count

A double divided by an integer cast to a double, such as a rate `d1.cast("float64") / users` or a mean computed as a sum over a count, can't overflow to `±inf`. A zero divisor already raises division by zero, and any other divisor is at least 1 in size. Sverify proves this (`Expr.mayInfBin_sound`), so it no longer assumes such an overflow or checks for it in the SQL it writes (#1787).

### A verified run on DuckDB leaves out checks the proof rules out

Where the contract's preconditions rule out an expression's errors, a verified run on DuckDB now writes that expression without its checks, the check that a double operation does not overflow to `±∞` included (#1787). The run checks the preconditions on its tables first, and only a run whose preconditions were checked, on a route through the reference, does this. Lean proves the expressions meet no issue there (`Expr.issues_nil_of_safe`, `Rel.duckdb_marks`). As on Polars, this rests on the data not changing between the input check and the run. `to_sql` keeps every check unless given a report's `unchecked`.

### A verified run leaves out the row numbering the result doesn't need

To give the rows in Lean's order, a run on DuckDB or Polars numbers them, and DuckDB first copies each input to do so. Where the checker proved that the observation can't see that order, a verified run now leaves the numbering out (#1787). Under the default multiset lens this holds when the result is deterministic (`check_deterministic_sound`). Under `rows="sequence"` it holds when the plan's last sort decides every row's place (`check_sequence_determined_sound`). This happens only on a run that checked the preconditions on its tables, on a route through the reference. `Report.to_sql` already wrote SQL this way for a multiset lens.

### A pending engine profile keeps the reference's ±∞ precondition

`verify(semantics="polars")` (or Spark's), whose report is the reference's
until the engine has a report of its own, dropped the reference's
precondition that no double overflows to ±∞ while labelling the report
`"reference"`. It now keeps it, as the reference's report does. Only
`semantics="duckdb"`, DuckDB's SQL lift, treats ±∞ as the value (#575).

### A bounded double `SUM` runs without its overflow checks

A double `SUM` or `AVG` whose column is bounded, over an input with a `max_rows` cap, can't overflow to `±∞` in any order an engine adds it (#1787). A verified run on DuckDB now writes it as a plain sum, without the second pass that checked for `±∞`. As with the other run-time checks, this happens only on a run that checked the preconditions on its tables. Sverify's bound for engine sums now also reads `-0.0` as zero (D35, amended).

### Proved rewrites run on an engine, in Lean

Sverify's Lean model now states what an optimization must prove before an
engine may run it ([#1787](https://github.com/AlexanderNenninger/substrait-lean/issues/1787), step 1).
A rewrite that refines the plan, exactly or up to the order of rows, gives an
engine run that the reference allows for the plan as written
(`Engine.Sound.of_refines`). A contract verified on the plan as written holds
on that run, with every bound computed from the written plan
(`Engine.contract_sound_rewrite`). A refinement at one node carries up through
every operator but `FETCH` (`analysis/Sverify/Analysis/Refines.lean`), and
`Engine.runPlan` falls back to the written plan when the engine does not
translate the rewrite or the rewrite fails the side condition's check. Nothing
runs the optimized plan yet: item 2 of the epic adds the per-rule gate.

### Seven proved rewrites run by default

`Report.run` now runs the rewritten plan where one of seven proved rewrites
applies and the run checked your preconditions on the data
([#1787](https://github.com/AlexanderNenninger/substrait-lean/issues/1787),
ruling 150): an implied filter, a filter the contract rules out, `DISTINCT`
or `GROUP BY` on a key, `fn(DISTINCT key)`, and a join to a keyed table none
of whose columns the query reads. The engine gets other SQL for those plans,
and under `rows="multiset"` the rows may come back in another order.
`run(check_requires=False)`, `run(optimize=False)` and `Report.to_sql` keep
the plan as written; `to_sql(optimize=True)` writes the rewrite, for data you
know meets the preconditions. The name `optimize` is provisional. The report's
`run_gate` says when the checker kept the plan as written. The bench and the
rules that stay off are in `docs/optimizations.md`, "The gate".

### Proved rewrites can run, rule by rule

Sverify can now run the rewritten plan in place of the plan you wrote, where
the checker proves the rewrite keeps the guarantee
([#1787](https://github.com/AlexanderNenninger/substrait-lean/issues/1787),
item 2). A gate turns each rewrite rule on or off, and a rule goes on only
with a measured gain and no loss on DuckDB, Polars or Spark
(`docs/optimizations.md`, "The gate"). `Report.run` and `Report.to_sql` take the
checker's plan to run on the translated and transfer routes. Elsewhere they run
the plan as written, as they do wherever a gate keeps it: the report names that
gate. Every rule starts off, so no result or written SQL changes.

### No overflow assumed where a division or product shrinks its operand

Sverify proves that a double divided by a value of at least 1 in size, or multiplied by one of at most 1, can't overflow to `±inf` (`BinFn.shrinks_fin`). Two common examples are a percentage `x / 100.0` and a rate `x * 0.01`. The same holds when a contract's ranges bound the divisor or factor, as in `x / y` with `y >= 1`. Sverify no longer assumes an overflow there, so a checked run drops the assumed check before the plan and the check in the SQL it writes (#1787).

### Written plans declare only the functions they call

A plan the checker writes (`--write`, a report's `optimized`, the plan to run and the assumed issues' check) used to declare all 153 functions sverify knows, about 11 KB of each plan. It now declares only those it calls, so a written plan is 0.6–3.3 KB where it was 11–13 KB, and the contract goldens' answers are 75 KB where they were 190 KB (#1787). A plan's digest is unchanged: it never read the declarations (`plan_digest`).

### Every refusal of the SQL lift names its construct and the SQL it refused

Each refusal of the SQL frontend sets `UnsupportedError.construct` (`"function md5"`, or keywords such as `"CORRELATED SUBQUERY"` and `"TRY CAST"`) and `UnsupportedError.sql`, the innermost part of the query being read, cut at 60 characters. With #1786 every refusal of both frontends names its construct ([#700](https://github.com/AlexanderNenninger/substrait-lean/issues/700), [#1788](https://github.com/AlexanderNenninger/substrait-lean/pull/1788)).

### Polars keeps the sign of a zero (D31)

The Polars engine made `-0.0` read as `0.0` and canonicalised scalar results, so a plan such as `cot(x)` for a row `x = -0.0` returned `+inf` on Polars where the reference and DuckDB give `-inf`. Reads and scalar results now keep their raw values, as the SQL writers do (#1461); only identity boundaries (comparison, group, join and window keys) read the zeros as one. A sum or difference gets IEEE's zero sign by a shim (`polars-zero-sign`), and so does `x ** y` (`(-0.0) ** 0.5` is `+0.0`). A double group key is the canonical zero (#1794).

### A double product's domain error names its cause

A product `x * y` of unbounded doubles is reported as a domain error (`0 * ±inf` is NaN), with the hint to bound the columns. With finite bounds the verdict is `proved_with_checks`: the overflow to `±inf` is checked on the data ([#1803](https://github.com/AlexanderNenninger/substrait-lean/issues/1803)).

### `STDDEV_*` bounds are proved

`Report.epsilon` of a `STDDEV_*` column of doubles is now proved on DuckDB
and Spark, as `VAR_*` and `COVAR_*` already were: an engine's square root of
its variance is within the reported bound of the reference's correctly
rounded root (`FloatBounds.StdModel.epsilon_stddev_cr`,
[#1807](https://github.com/AlexanderNenninger/substrait-lean/issues/1807)).
Polars stays tested until its `VAR_*` algorithm is proved (#1808).

### The covariance proof is stated for any merge

The covariance's error invariant is now proved for any merge of pairs that meets
`CMergeSpec` (`cInv_merge_of`), over the bound's constants (`CConst`), with
DuckDB's merge as one instance at its own constants (`chan_spec`,
`CConst.chan`). This is the first step toward proving Polars's `COVAR_*` and
`CORR` (`stat_algo`), whose merge is Schubert and Gertz's
([#1808](https://github.com/AlexanderNenninger/substrait-lean/issues/1808), ruling 271).

### Polars's `COVAR_*` and `CORR` rows are proved

Polars's `CORR` is now proved within `StatProps`' bound, at the same constants
as DuckDB's (`FloatBounds.StdModel.core_corr_polars`,
[#1808](https://github.com/AlexanderNenninger/substrait-lean/issues/1808),
ruling 271). Polars's `agg.stat` `stat_algo` row, which `COVAR_*` and `CORR`
share, is now proved, so `proved_on` lists Polars for `COVAR_*` columns.

### Polars's `COVAR_*` bound is proved, with a looser leading constant

Polars's `COVAR_*` is now proved within `StatProps`' bound at Schubert and
Gertz's constants (`stat_algo` `SCHUBERT_GERTZ`, `StatTol.sg`,
`FloatBounds.StdModel.core_cov_polars`,
[#1808](https://github.com/AlexanderNenninger/substrait-lean/issues/1808),
ruling 271). Its leading constant loosens from 71 to 107, so a plan whose
stated tolerance sits between the two can change from verified to not verified
on Polars. DuckDB's and Spark's bounds are unchanged. Polars's `COVAR_*` and
`CORR` share one `stat_algo` row, which stays tested until Polars's `CORR` is
proved.

### Polars's `VAR_*` and `STDDEV_*` bounds are proved

`Report.epsilon` of a `VAR_*` or `STDDEV_*` column of doubles is now proved on
Polars as on DuckDB and Spark: two-pass blocks, Welford's update and Schubert
and Gertz's merge, in any order and tree, keep the variance within the
reported bound (`FloatBounds.StdModel.core_var_polars`,
[#1808](https://github.com/AlexanderNenninger/substrait-lean/issues/1808)).
`proved_on` lists Polars for `VAR_*` and `STDDEV_*` columns. Polars's `COVAR_*`
stays tested against a fuzzed bound.

### The corrected two-pass bound is proved

`FloatBounds.StdModel.corrTwoPass_error` bounds the textbook formula
`Σ d² − (Σ d)² / n` applied to doubles shifted by any constant, which is how
sverify writes Snowflake's `VAR_*` (values minus their group's mean), with
both sums added in any order an engine may use
([#1810](https://github.com/AlexanderNenninger/substrait-lean/issues/1810)).
For the group's mean the bound is `(2n + 9) u S` to first order.

### Errors name the missing extra

A call that names an engine sverify installs as an extra, when that engine is
not installed, raises `ImportError` with the install command:
`sv.connect("polars")`, `sv.verify(..., semantics="polars")`,
`report.run(con, "polars")` and `sverify.sql.dialect_of("spark")` say
`engine 'polars' is not installed: pip install 'sverify[polars]'`, where they
said "unknown engine"
([#183](https://github.com/AlexanderNenninger/substrait-lean/issues/183)). A
test checks every entry point of an extra on a bare install.

### sverify-dbt reads dbt's files as UTF-8 on every platform

`sverify-dbt` names `encoding="utf-8"` where it reads dbt's `manifest.json`
and the selectors file it writes, so a project with non-ASCII names or
descriptions reads the same on Windows as elsewhere
([#183](https://github.com/AlexanderNenninger/substrait-lean/issues/183)).

### Text files are read and written as UTF-8 on every platform

sverify names `encoding="utf-8"` wherever it reads or writes a text file: the
SQL files of `sverify check`, ODCS contracts, OpenLineage files, sink records,
secrets files and the proof cache. On Windows, Python's default is the
locale's code page (cp1252), so non-ASCII text in those files failed or was
misread there
([#183](https://github.com/AlexanderNenninger/substrait-lean/issues/183)).

### The CLI's time budget stops cleanly where there is no SIGALRM

On Windows, `sverify check --timeout` (and `SVERIFY_TIMEOUT`) now raises the
budget's error in the main thread when time runs out, so the command prints
what it proved before stopping, as on Linux and macOS. Before, only the
watchdog stopped it, ending the process without the partial report
([#183](https://github.com/AlexanderNenninger/substrait-lean/issues/183)).

### Windows paths in table names, file URIs and `check --fix`

Three fixes from the Windows trial
([#183](https://github.com/AlexanderNenninger/substrait-lean/issues/183)):

- A Delta source at a Windows path (`C:\lake\orders`) is named `orders`. It
  was named after the whole path, so a refresh, its sink record and a resume
  looked it up under another name.
- A `file:` URI keeps its drive and host: `file:///C:/db/t` and
  `file://C:\db\t` are read under `C:`, where native scans (DuckDB, Polars,
  Spark) looked under the current drive's root.
- `sverify check --fix` and `--diff` keep a file's line endings. A file with
  `\r\n` endings came back with `\r\r\n` on Windows, and `--diff` showed
  every line as changed.

### Fixed: Spark's IEEE division by `-0.0`

A division of doubles under `on_division_by_zero` = `IEEE` (what `semantics="duckdb"` asks for) returned the opposite infinity on Spark for a `-0.0` divisor: `1 / -0.0` gave `+inf` where the reference gives `-inf`, in every release since 0.2.0. Spark now writes the plain `/`, so an IEEE division by a zero of either sign raises on Spark (`DIVIDE_BY_ZERO`), as Spark's engine model states; DuckDB SQL with a zero divisor raises there where DuckDB returns `±inf`. Snowflake's division was the plain `/` already.

### Fixed: a rounded, cast or compared double that an engine computes within a bound

A projection that sends a double through `floor`, `round`, a cast to an integer,
a decimal or text, or a comparison was PROVED on an engine that computes the
double only within a bound, and could return another integer or truth value
there: `floor(x / 49.0)` was `0` on Polars, whose quotient by a constant lands
one ulp below `1`. Such plans are now refused on those engines, as a filter on
the same double is (#568's threshold rule), and run where the double is exact;
a precondition that keeps the value away from the threshold lifts the refusal
([#1849](https://github.com/AlexanderNenninger/substrait-lean/issues/1849), ruling 275).

### A report read back keeps its run-time checks

`Report.to_json` now writes what a run checks on the data (the margin checks of threshold filters on double sums, the pair counts of as-of joins and the as-of join's cap) and `Report.from_json` reads it back; a plan read by `Report.from_substrait` keeps the cap ([#1863](https://github.com/AlexanderNenninger/substrait-lean/issues/1863)).

### An integer cast to a wide DECIMAL is read as a decimal (corrected rule)

Sverify used to read an integer's cast to `DECIMAL(p, 0)` with 19 or more digits as the integer itself, a rule from before decimals were modelled. Arithmetic after such a cast was then checked and written at 64 bits, where the plan computes it at `p` digits: `CAST(i AS DECIMAL(38, 0)) * j` was reported as `may fail: overflow` and refused ([#1876](https://github.com/AlexanderNenninger/substrait-lean/issues/1876)). The cast is now read as the plan declares it, as any other cast to a decimal:

- arithmetic after the cast is checked at `p` digits, so such products and sums prove where they fit;
- the result column is `DECIMAL(p, 0)` where it was an integer;
- the public Snowflake writer, which computes no decimal as the reference does yet (#27), refuses such a plan where it wrote 64-bit integer arithmetic before.
- a decimal's truncation and rounding to an integer keep their operand's bounds, so more casts of a decimal back to an integer prove: `CAST(CAST(i AS DECIMAL(38, 0)) AS BIGINT)` proves with no precondition.

### Long IN lists check in milliseconds

The checker's time for `x IN (...)` grew exponentially with the list's length:
2.5 s for 11 literals, minutes for 13. Checking each `OR`'s right operand
re-analysed the left one several times, and an `IN` list nests its `OR`s on
the left. A list of 50 literals now checks in under 0.1 s
([#1877](https://github.com/AlexanderNenninger/substrait-lean/issues/1877)).

### ODCS: `missingValues` rules that list values read

`odcs.read` raised `TypeError` on a `missingValues` rule that listed values. It now reads the rule as the column being neither NULL nor one of the values (#1886).

### ODCS: a fractional row cap reads

`odcs.read` reads a `rowCount` cap such as `mustBeLessOrEqualTo: 2.5` as `max_rows(2)`, where it used to skip it as a lower bound.

### to_substrait casts the narrower input of a set relation

A set relation whose inputs differ in decimal precision (a full outer join of two sums) is written with a cast of the narrower input to the wider precision at the same scale, and reads back (#1904). It was refused for the time between #2106 and this change.

### Substrait export: a set relation whose inputs differ in type is refused

`to_substrait` refuses a plan whose set relation has inputs of different column types, decimals of two precisions for example, which Substrait does not allow. It used to write a plan the Substrait validator rejects (TPC-DS q51). `report.to_sql(dialect)` writes the plan for an engine.

### float32 columns, interval casts, and unread columns under SQL conditions

- Sverify reads float32 (`REAL`) columns and constants: it passes them through,
  compares, orders and groups them, takes their `min` and `max`, and casts them
  to double. A run returns float32 where `Report.output` says float32, on every
  engine, and a float32 constant arrives bit for bit. Every use whose result
  depends on the width stays refused with the step named: arithmetic, `SUM`, `AVG`
  and the statistical aggregates, `round`, and casts to strings, decimals and
  `REAL` ([#1908](https://github.com/AlexanderNenninger/substrait-lean/issues/1908),
  [#417](https://github.com/AlexanderNenninger/substrait-lean/issues/417), ruling 186).
- In SQL, a `REAL` next to an integer or decimal constant is compared as a `REAL`, as
  DuckDB does (`0.3::REAL = 0.3` is true; fact `duckdb-coerce-real`). The constant is
  rounded once, as DuckDB rounds it; one that would round twice (an integer past 2^53,
  a decimal whose nearest double is halfway between two singles) is refused.
- A double constant `-0.0` keeps its sign in the written plan and on Polars.
- An integer cast to an interval of weeks, days, hours, minutes or seconds,
  `n.cast("interval('D')")`, is read as `n.as_interval("D")`
  ([#1926](https://github.com/AlexanderNenninger/substrait-lean/issues/1926)).
- A SQL `ensures` condition on an Ibis transformation no longer fails on a binary
  or map column that nothing reads
  ([#1958](https://github.com/AlexanderNenninger/substrait-lean/issues/1958)).
- Binary values are refused by design, with advice that holds on every engine:
  encode them as text at the source (hex or base64), or leave the column out
  ([#1918](https://github.com/AlexanderNenninger/substrait-lean/issues/1918)).

### Aggregates and windows over expressions

`mode()` of an expression ([#1909](https://github.com/AlexanderNenninger/substrait-lean/issues/1909)), window partitions and sort keys that are expressions ([#1930](https://github.com/AlexanderNenninger/substrait-lean/issues/1930)), `quantile()` of several fractions ([#1910](https://github.com/AlexanderNenninger/substrait-lean/issues/1910)) and `nunique()` of whole rows ([#1912](https://github.com/AlexanderNenninger/substrait-lean/issues/1912)) are read: the Ibis producer projects the expressions into columns first, writes one measure for each fraction and counts the rows left after a `DISTINCT`.

### Casts of booleans to numbers, and of lists

- `CAST(b AS INT)` and `CAST(b AS DOUBLE)` of a boolean are 1, 0 or NULL, so
  `b.cast("int64").sum()` counts the trues
  ([#1911](https://github.com/AlexanderNenninger/substrait-lean/issues/1911)).
- A list casts element by element, `transform(l, x -> CAST(x AS t))`. Polars runs it;
  the SQL engines refuse the lambda until
  [#348](https://github.com/AlexanderNenninger/substrait-lean/issues/348). A cast of a
  struct is refused by design: sverify cannot build a struct
  ([#1919](https://github.com/AlexanderNenninger/substrait-lean/issues/1919), ruling 186).

### `first(order_by=)`, `last(order_by=)` as windows and `arbitrary()`

`first(order_by=)` and `last(order_by=)` over a window ([#1913](https://github.com/AlexanderNenninger/substrait-lean/issues/1913)) are read as `FIRST_VALUE` / `LAST_VALUE` over the whole partition in that order, as Ibis writes them. `arbitrary()` ([#1920](https://github.com/AlexanderNenninger/substrait-lean/issues/1920)) is read as `first()` without an order: a non-NULL value of the group, proved as membership, reported as the engine's choice unless the group is a key.

### `group_concat` over a window, RANGE frames over `timestamptz`

`group_concat(sep=)` as a window function ([#1915](https://github.com/AlexanderNenninger/substrait-lean/issues/1915)) joins the frame's non-NULL strings in the window's order, on DuckDB. RANGE frames with interval offsets accept a timestamp with time zone as the sort key ([#1931](https://github.com/AlexanderNenninger/substrait-lean/issues/1931)).

### Quantile of a decimal: the refusal names the cast

`median()` and `quantile()` of a decimal column stay refused, by design: DuckDB truncates a double interpolation, and Spark and Polars return doubles, so no engine gives one value ([#1921](https://github.com/AlexanderNenninger/substrait-lean/issues/1921)). The message says to cast the column first (`x.cast("float64").quantile(q)`), which verifies and runs on DuckDB.

### A double cast to a timestamp is read as seconds

Sverify reads Ibis's `x.cast("timestamp")` of a double as seconds since the
epoch, as DuckDB's `to_timestamp` does: the microseconds are `x * 1e6`
computed as a double and rounded half to even, so `2.5e-6` seconds is 2
microseconds ([duckdb-to-timestamp-double](../engines/duckdb/facts/duckdb-to-timestamp-double.json)).
A value outside the timestamp range raises. `try_cast` and a cast to a
timestamp with a time zone stay refused
([#1922](https://github.com/AlexanderNenninger/substrait-lean/issues/1922)).

### Dates and times: more Ibis constructs

Ibis `date_bin`/`delta` of literal timestamps (#1924), a date part such as
`iso_year` of a constant date (#1927), a date or timestamp moved by a column's
count of months or years (#1925, the day cut to the month's length, as DuckDB
does) and `ibis.timestamp(y, m, d, h, mi, s)` of integer columns (#1928, with
DuckDB's ranges for the time) are read.

### Ibis `unnest(keep_empty=True)`

An empty or NULL list gives one row with a NULL element (#1917), as DuckDB,
Polars and Spark's `explode_outer` do. `unnest(offset=)` stays refused.

### SQL lift: GROUP BY ALL, QUALIFY and strftime

`GROUP BY ALL` groups by the select items without an aggregate, `QUALIFY`
filters a window column, and `strftime(ts, fmt)` with a constant format of
`%Y %m %d %H %M %S %j %%` is read (#1991, #319). `current_date` and `now()`
stay refused, naming the function; pass the date in as a column or a constant.

### Ibis reads `truncate("ms")` and `truncate("us")`

`ts.truncate("ms")` and `ts.truncate("us")` of a timestamp are read as `date_trunc('millisecond', …)` and `date_trunc('microsecond', …)`, which Lean, DuckDB, Polars and Spark already modelled ([#1929](https://github.com/AlexanderNenninger/substrait-lean/issues/1929)). Nanoseconds stay refused. A cast of a timestamp to a number stays refused by design (DuckDB has no such cast; the replay ledgers say why); a number to a timestamp waits on the question of #1933's reading ([#1922](https://github.com/AlexanderNenninger/substrait-lean/issues/1922)).

### A literal column has its declared width

A column projected from an integer literal now has the literal's declared type's
width, not its value's: `ibis.literal(0, "int64")` starts a 64-bit column, so
adding to it is checked at 64 bits, where sverify used to report `may fail:
overflow` at 8 bits and refuse the plan. An `int8`, `int16` or `int32` literal
keeps its narrower width ([#1934](https://github.com/AlexanderNenninger/substrait-lean/issues/1934)).

### sverify-dbt reads more row-level tests

`sverify-dbt` maps the regex, LIKE, length and column-pair tests of dbt-expectations, and `not_accepted_values` and `not_empty_string` of dbt-utils, to conditions sverify proves ([#1936](https://github.com/AlexanderNenninger/substrait-lean/issues/1936)). A regex test with `flags` is listed as not checked, with the reason.

### SQL lift and plans without a table: more functions

The SQL lift reads `radians(x)` and `degrees(x)` (#1938), `right(s, n)` with a
column or expression for `n` (#1942), `str_split` inside the arguments of
another `str_split` (#1940) and a `WITH` in front of a `UNION`, `EXCEPT` or
`INTERSECT` (#1939). A plan that reads no table, as an Ibis scalar expression
makes, now runs on DuckDB (#1916); Polars refuses it, naming the construct.

Under `semantics="duckdb"`, the lifted integer `%` lists `MIN % -1` as an issue, since DuckDB raises there (#2058); a bound on either operand discharges it. DuckDB, Polars and Spark run the guard; an engine that cannot raise it refuses the plan and names it.

### sverify-dbt reads row-count and column-set tests

`expect_table_row_count_to_equal` and `expect_table_row_count_to_be_between` become a cap on the model's rows (`sv.max_rows`): proved from the upper bound in a model's tests, and a precondition when an input states it. A lower bound above 0, `group_by` and `row_condition` are refused by name. `expect_table_columns_to_match_set`, `…_match_ordered_list`, `…_contain_set`, `…_not_contain_set`, `expect_table_column_count_to_equal`, `…_be_between` and `expect_column_to_exist` are decided from the model's columns, without a proof. Tests of two relations or of a lower bound (`equal_rowcount`, `recency`, `…_distinct_count` and others) are listed as not checked, each with the reason ([#1937](https://github.com/AlexanderNenninger/substrait-lean/issues/1937)).

### Nested double arithmetic in DuckDB SQL checks in under a second

`sv.verify` of DuckDB SQL under `semantics="duckdb"` took time exponential in
how deeply double arithmetic nests: six chained divisions took 193 s
([#1952](https://github.com/AlexanderNenninger/substrait-lean/issues/1952)).
Each operation's NaN and infinity handling names its operands several times,
and the lift copied a nested operand once per mention. It now computes a
nested operand once, as a column below the `SELECT` list, wherever every row
evaluates it anyway, so the plan grows linearly: ten divisions check in about
0.6 s. The checker also keys a projection's declared column types by a short
encoding of its expressions, which makes the check of a plan 10 to 20
projections deep 13 to 20 times cheaper.

### `odcs.read` reads id paths to properties without an id

An id path such as `schema/products_obj/properties/id` names a property with no
`id` of its own by its `name`, as ODCS's example `schema/relationships.odcs.yaml`
writes it, so both foreign keys of that example read as `sv.references`. A
relationship sverify leaves unread now says why: it is not a foreign key, it
names no single column the contract defines, or it is a composite key (#2223)
(#1956).

### ODCS: patterns and object-level foreign keys

`odcs.read` reads `logicalTypeOptions.pattern` as a search condition (ODCS's patterns are unanchored) when the pattern is in the regular-expression subset all engines agree on ([#1957](https://github.com/AlexanderNenninger/substrait-lean/issues/1957)), and reads foreign keys written on the schema object and references by id path (`schema/<object id>/properties/<property id>`) as `references` ([#1956](https://github.com/AlexanderNenninger/substrait-lean/issues/1956)). A composite foreign key is listed as unread: `references` takes one column. A condition whose SQL holds braces, such as `{8}`, no longer breaks the condition query.

### Binary and map columns pass through

Sverify carries a column of a type it does not read, such as binary or a map,
through a plan unchanged on DuckDB, Polars and Spark: a `SELECT *` over a table
with a binary or map column, a filter or join on other columns, a sort on
others, `UNION ALL` and `LIMIT`. `IS NULL` and `IS NOT NULL` read such a column.
Any other use is refused, and the message names it: a function, comparison or
cast of the column, a filter, join, sort, grouping or partition on it, and
`DISTINCT` over it. A binary constant stays refused
([#1958](https://github.com/AlexanderNenninger/substrait-lean/issues/1958),
[#1918](https://github.com/AlexanderNenninger/substrait-lean/issues/1918)).

### A CASE of constants has its declared width

A column computed by a `CASE` whose branches are integer constants now has the
width their declared type gives, as a literal column does since
[#1934](https://github.com/AlexanderNenninger/substrait-lean/issues/1934):
`CASE WHEN x > 0 THEN 100 ELSE 0 END` of `BIGINT` literals is a 64-bit column, and
`e * e` of it is no longer reported as an 8-bit overflow. A `CASE` of `TINYINT`
constants stays 8 bits ([#1968](https://github.com/AlexanderNenninger/substrait-lean/issues/1968)).

### Six more DuckDB rows are proved

DuckDB's `division_type`, `round`'s rounding, NaN equality, `substring`'s
negative start, `LIKE`'s case sensitivity and string positions are now
proved by the generated lowering (`Lowering.duckdb_exact`), so a plan that
reads them no longer lists them as tested rows
([#1985](https://github.com/AlexanderNenninger/substrait-lean/issues/1985)).
DuckDB's integer powers are named as a shim, written as checked products.

### `sv.asof_join(how="left")` keeps every left row, proved

Sverify now proves that a left as-of join has one output row per left row:
every result the reference allows has as many rows as the left table
(`AsofSite.left_exactly_one`,
[#1992](https://github.com/AlexanderNenninger/substrait-lean/issues/1992)).
The checker's as-of sites report whether a plan has the shape the theorem is
about (`left_exact`).

### A left key survives `sv.asof_join`

A key of the left table that `requires` states is now proved a key of
`sv.asof_join`'s output, for `how="left"` and `how="inner"`: `unique(order_id)`
on the facts gives `unique(order_id)` after the join
([#1992](https://github.com/AlexanderNenninger/substrait-lean/issues/1992)).
The key analysis keeps a dependency through a projection's copies of the
columns it depends on, which helps any plan that renames or reorders columns
above a join.

### A key survives a GROUP BY of the key and its attributes

`unique(customer_id)` on the input now proves `unique(customer_id)` after `GROUP BY customer_id, name`, and after the same grouping of `customers LEFT JOIN orders`. Sverify carries functional dependencies through the plan (a key gives every column, and a join's left side keeps its dependencies), and a dependency onto a key makes its left side a key ([#1993](https://github.com/AlexanderNenninger/substrait-lean/issues/1993)).

### sverify-dbt suggest names the input test that proves a model test

`sverify-dbt suggest` tries `not_null` on the seed and source columns no test covers when a model test fails because a row may fail it, and names the minimal set that proves the test, such as `not_null` on `raw_orders.ordered_at` for `fct_daily_revenue.not_null(order_day)`. It used to print that nothing more was provable ([#1994](https://github.com/AlexanderNenninger/substrait-lean/issues/1994)).

### sverify-dbt fails a refused model with an enforced contract

`sverify-dbt check` exits 1 under the default `--fail-on contract` when sverify refuses a model whose contract is enforced, and names the refusal on stderr; it used to exit 0 on exactly the model it could not read ([#1995](https://github.com/AlexanderNenninger/substrait-lean/issues/1995)). A refused model without a contract still exits 0.

### Pipelines ignore an unused map, struct or binary column

A pipeline over a table with a map, struct or binary column no step mentions refreshes, as `verify` does, with or without `requires`. The plans of the view's strategies (delta rules, state per group, touched groups, semi joins) read the columns the view and its conditions mention (#1996).

### Clearer first hour: run-time checks, constants, quarantine, refresh summary

- A report that holds with checks reads "proved with checks: 1 run-time check" (it said "1 assumption"), matching the `while it runs:` lines below it.
- Double constants print as Python writes them: `amount * 3.0 + 1.0`, not `amount * 3.000000 + 1.000000`, and `value * 3.0000001` keeps its digits.
- `sverify check`'s "Not proved" lines say each postcondition in words (`total < 5: it may be FALSE on some rows`), as its guarantees do.
- `sverify check` lists a node's quarantine table among its credentials only where a precondition sets rows aside (`on_violation="quarantine"`).
- `Refresh.summary()` is one line per node for every refresh: a first refresh reads "paid: computed, requires checked on data, created v1: +2 −0", and what is notable (a recompute, a schema change) leads the line; `str()` keeps the full entry.

([#1997](https://github.com/AlexanderNenninger/substrait-lean/issues/1997))

### Install lines lead with the engine, and a refused run names its postcondition in words

- The install sections of `python/README.md`, `docs/getting-started.md`, `docs/engines.md` and the `sverify` skill lead with `pip install 'sverify[duckdb]'`, which the first example needs; `pip install sverify` follows as the verify-only install.
- `UnverifiedRunError` and the unverified-refresh warning say `ensures total < 5 is not proved`, as `sverify check` does, with the Python syntax left out.

([#1997](https://github.com/AlexanderNenninger/substrait-lean/issues/1997))

### A rewrite no longer runs where the plan as written may raise

`Report.run` could run a proved rewrite that dropped the part of the plan
that raises, such as a left join's unused input whose `SUM` may overflow, and
return rows where the reference raises
([#2006](https://github.com/AlexanderNenninger/substrait-lean/issues/2006)).
The rewrite now runs only where neither the plan as written nor the rewrite
has an issue; otherwise the engine runs the plan as written, and `run_gate`
says `issues`.

### The default semantics' SQL lift is proved against DuckDB

SQL lifted under `semantics="reference"` now uses the proved entries of the
lift's reference table, and Sverify proves that each of them, wherever it gives
a value, gives DuckDB's (`liftReference_refines_duckdb`, D54,
[#2008](https://github.com/AlexanderNenninger/substrait-lean/issues/2008)).
`CAST(DOUBLE AS BIGINT)` stays refused under the reference (D55), now with the
refusal text of the Lean table.

### Wordings that match their theorems

The PyPI page, `Verdict.PROVED`, `ViewContract.deterministic` and `verify`'s `semantics` docstring say what the theorems state: the proof holds for the model of each engine's functions, and that the model matches the engine rests on tests ([#2009](https://github.com/AlexanderNenninger/substrait-lean/issues/2009)).

### A decimal average over a window stays within its inputs

`AVG` of a decimal column over a window now keeps the bounds of the values it averages, as a grouped `AVG` already did. A sum minus its average per partition, or a ratio that divides by that average, no longer reports an overflow or a division by zero that its inputs' bounds rule out ([#2015](https://github.com/AlexanderNenninger/substrait-lean/issues/2015)).

### Assumed issues are checked by a plan whose result is the verdict

A report's assumed issues (an integer `SUM` that must fit 64 bits, an
operation on finite doubles that must not give `±∞`) were checked by guards
inside the plan an engine runs. DuckDB and Spark skip an expression the result
does not need: a column nothing reads, one under a filter or a limit pushed
below it, one joined to an empty input, one under a `count(*)`. There a run
returned rows where the reference raises
([#2018](https://github.com/AlexanderNenninger/substrait-lean/issues/2018)).
`Report.run` now first runs a check plan the checker writes from the plan as
written (`assumed_check` in the report's JSON), on the run's own engine: one
row, one column per place where an issue may occur, aggregates every engine
computes. A batch on which an issue occurs is refused with a
`PreconditionError` before the run. The guards inside the plan stay. The
DuckDB run of the whole plan before another engine's run is gone, and so is
`ProfilePlugin.checks_assumed` and `check_inputs`'s `assumed_checked`.

### Spark names a parser refusal

When Spark's parser refuses the SQL sverify wrote for a plan as too complex (a nest of about 80 levels), the run raises `UnsupportedError` with the statement's size and the fact `spark-exec-parser-depth` in place of Spark's `FAILED_TO_PARSE_TOO_COMPLEX` error
([#2030](https://github.com/AlexanderNenninger/substrait-lean/issues/2030)).

### DuckDB 2.0.1 is probed

DuckDB 2.0.1 joins 2.0.0 as a probed version of the DuckDB table (`alsoProbed`). The sqllogictests that changed between the tags were replayed at 2.0.1: the disagreements each cite an engine fact or an open issue ([#2045](https://github.com/AlexanderNenninger/substrait-lean/issues/2045), [#2376](https://github.com/AlexanderNenninger/substrait-lean/issues/2376)).

### Engine versions: one range per profile

Each engine profile now covers one range of engine versions: the minor releases its facts were probed at (D70, amending D14). The engine packages depend on that range, `duckdb>=2.0.0,<2.1`, `polars>=2.1.0,<2.2` and `pyspark>=4.3.0,<4.4`, and sverify-dbt's DuckDB bound is the same; a test holds each bound to its profile. A run on an unprobed patch inside the range warns (`EngineVersionWarning`) and records the version on its route as `Route.unprobed_version`, also in the report JSON, and the route's evidence line says "this run is on 2.0.1, unprobed". A run on another minor is refused (`EngineVersionError`, which names the range); before, only another major was. `run(..., unverified=True)` now also runs a proved plan on a refused version, unverified. A Spark session's own version decides. `warnings.simplefilter("error", sverify.errors.EngineVersionWarning)` refuses every unprobed version ([#2052](https://github.com/AlexanderNenninger/substrait-lean/issues/2052)).

### What an unproved run does where the reference raises

The docs say it: an unproved run does what its engine's facts record at the probed version, and no theorem covers it. The integer-overflow row of the pitfalls table names the versions and links the facts ([#2054](https://github.com/AlexanderNenninger/substrait-lean/issues/2054)).

### A double sum under `semantics="duckdb"` keeps its overflow check

Under `semantics="duckdb"`, a `sum` or `avg` of doubles no longer drops the overflow to `±∞` from its issues: DuckDB's running sum overflows where the model's exact sum stays finite (`avg(1e308, 1e308)` is `inf` in DuckDB), so a verification over an unbounded double column is `proved_with_checks` where it was `proved`, and a run refuses a batch that overflows. A scalar operation's `±∞` stays the engine's value there. The check also tests the total for NaN where no input is NaN: partial sums that overflow in both directions combine to NaN ([#2057](https://github.com/AlexanderNenninger/substrait-lean/issues/2057)).

### The catalogue's prose names where the facts are

`catalogue/` points to `engines/<engine>/facts/` for the engine facts, and its feature notes no longer present DataFusion as a current engine ([#2081](https://github.com/AlexanderNenninger/substrait-lean/issues/2081)).

### `sverify contract export` drops `--format`

`sverify contract export` writes ODCS, its one format, so its `--format odcs` flag is gone: drop it from the command. The flag chose nothing, and the 1.x promise keeps a flag for good once 1.0 ships ([#2081](https://github.com/AlexanderNenninger/substrait-lean/issues/2081)).

### The refusal of a duration compared with an interval of days or months gives its own reason

A comparison of a duration (`ts - ts`, `d - d`) with an interval of days or months is still refused, and the message now says why: durations compare as microseconds, and no month length suits every engine. Write the interval in hours or seconds ([#2081](https://github.com/AlexanderNenninger/substrait-lean/issues/2081)).

### `power` is strict in a NULL base

`power(x, 0)` is NULL for a NULL `x`, as DuckDB, Polars and Spark give it. It was the constant 1: the parser, the SQL plan reader and the Polars engine folded a literal zero exponent, and the base was never evaluated. A proof that `power(x, 0)` is not NULL now needs `x` not NULL. For a non-NULL `x` the result is still 1, NaN and `±inf` included. On Spark, a double `power(x, 0.0)` is refused with the other double powers ([D71](decisions.md#d71-power-is-strict-in-both-arguments), part of [#2081](https://github.com/AlexanderNenninger/substrait-lean/issues/2081)). Every incremental sink is recomputed once at the upgrade, since a stored plan keeps `power(x, 0)` and the stored 1 is no longer the reference's value.

### A typed NULL beside a nested call keeps its type in the written plan

`CAST(NULL AS DOUBLE)` projected beside a nested call such as `-(d + d)` was written as an `i64` NULL, so Polars returned an `int64` column and DuckDB an untyped one. The written plan now keeps the declared type (#2102).

### A condition of `NOT NULL` takes the ELSE branch in the written SQL

A `CASE WHEN NOT CAST(NULL AS BOOLEAN) THEN a ELSE b END` in a written plan took the THEN branch, because the writer folded `NOT NULL` to `TRUE`. `NOT NULL` is NULL, and the CASE takes ELSE, as the reference and the engines' own SQL do.

### A stated float tolerance keeps the plan as written

Under `sv.equivalent(floats=sv.within(...))`, an engine now runs the plan as written in place of the checker's rewrite, as it already did under `floats="plan"`. The exception is a plan where the rewrite is proved safe at every engine's doubles: one with no double and no open measure. The report names the gate (`run_gate` is `"near"`) ([#2105](https://github.com/AlexanderNenninger/substrait-lean/issues/2105)).

### The SQL lift refuses `lpad` and `rpad` past 2^20 characters

`lpad(s, n, p)` and `rpad(s, n, p)` with a constant `n` over 1,048,576 characters are refused, with the reason. The lift writes the fill as a constant of `n` characters, and `lpad('', 1100000000, '😀')` built 4.4 GB of it before DuckDB refused the query at its string limit ([#2135](https://github.com/AlexanderNenninger/substrait-lean/issues/2135)).

### A FLOAT cast to an integer in DuckDB SQL is refused

A DuckDB SQL `CAST(x AS INTEGER)` of a `FLOAT` (REAL) is refused as the cast
of a `DOUBLE` is: DuckDB rounds it to the nearest integer, and the model's cast
truncates. Sverify used to prove the truncated value, 0 for `0.55::FLOAT`
where DuckDB gives 1. The message names spellings that lift, with
`CAST(x AS DOUBLE)` in place of the `FLOAT`
([#2152](https://github.com/AlexanderNenninger/substrait-lean/issues/2152)).

### SQL lift: `MEDIAN` of a date, timestamp or FLOAT is refused

DuckDB interpolates the median of a date, timestamp or FLOAT (`2024-01-05 12:00:00` for the days 1 to 10) where the lift took the lower middle, a different value ([#2153](https://github.com/AlexanderNenninger/substrait-lean/issues/2153)). The lift now refuses it and names the rewrite: `quantile_disc(x, 0.5)` for the lower middle, or a cast to DOUBLE.

### `signbit` at zero, and black-box refusals in a long-lived checker

Lean now evaluates DuckDB's `signbit` at `+0.0` and `-0.0` (FALSE and TRUE), and refuses it at NaN only. A call Lean does not evaluate (`signbit` of NaN, `string_split('', '')`) is refused every time. Before, the second such call in one checker process read NULL and was reported as a broken law ([#2154](https://github.com/AlexanderNenninger/substrait-lean/issues/2154)).

### `drop_null` of no column verifies

An Ibis `drop_null([])` (an empty subset, or a table with no column to test) no longer crashes the producer with an `IndexError` ([#2155](https://github.com/AlexanderNenninger/substrait-lean/issues/2155)). With `how="any"` every row stays; with `how="all"` none does, as DuckDB gives.

### Fixed

- The SQL writer no longer refuses `corr` and `cov` of booleans (`(t.G > 34.0).corr(t.G <= 34.0)`) after the checker accepted them: it read `abs` of a double built from an `IF` as an integer `abs`, as Lean's parser does not ([#2158](https://github.com/AlexanderNenninger/substrait-lean/issues/2158)).

### Written list_sum raises sverify's tagged check

`list_sum` past 64 bits now raises sverify's own tagged check ("list_sum out of range") in the written SQL, instead of DuckDB's untagged cast error. The report and the semantics are unchanged (#2162).

### The report lists an ordering comparison of lists

A DuckDB SQL query that orders lists (`<`, `<=`, `>`, `>=`, `BETWEEN`, `greatest`, `least`) now shows a dialect difference, `list_null_order`, in `Report.dialect_differences`, under every semantics. Where a NULL element decides the order, the plan gives NULL and DuckDB orders the NULL last: `[1,2] < [1,NULL,3]` is NULL here and TRUE on DuckDB (part of [#2163](https://github.com/AlexanderNenninger/substrait-lean/issues/2163)). The verdict is unchanged.

### SQL lift: a CTE named like an input no longer hides the input's qualified name

With an input keyed `main.orders`, `WITH orders AS (SELECT ... FROM orders) SELECT ... FROM orders` was refused as an unknown table: the lift skipped every table named like a CTE anywhere in the query. It now skips only the names a CTE has in scope, so the CTE's body reads the input ([#2169](https://github.com/AlexanderNenninger/substrait-lean/issues/2169)). A CTE named like its own source table already lifts since [#2166](https://github.com/AlexanderNenninger/substrait-lean/issues/2166)'s fix.

### A sorted result is sorted once

Under a multiset observation, the SQL Sverify writes for a result that ends in a sort, or a top-N, sorts by the sort's own keys. It no longer numbers the rows by those keys and sorts again by the number. Spark and Snowflake write this by default, and DuckDB's checked runs do where the order of ties can't be observed (#2186).

### A CASE over doubles on Polars runs in the memory of its input

A `CASE` around ordering comparisons of doubles took 5 to 6 GB on Polars for a 64-row table: the plan Polars collects has no common-subexpression elimination, and the lowering wrote a nested operand six times per comparison and listed an operand's issues once per read. Each operand is written once and each distinct issue is checked once; the same plan peaks near 500 MB
([#2210](https://github.com/AlexanderNenninger/substrait-lean/issues/2210)).

### `substrait-check --help`

The Lean checker prints a usage page for `--help` and `-h`: its flags grouped
(checking a plan, diagnostics, serving, tables and coverage), one line each,
with an example and the exit codes. An unknown flag, a flag used without its
file and a file it can't read are usage errors with one line on stderr and
exit 2, where they ended in an uncaught exception before
([#2239](https://github.com/AlexanderNenninger/substrait-lean/issues/2239)).
The flags keep their names.

### `repeat('', n)` returns at once

The checker returns `''` for `repeat('', n)` without counting to `n`, so a plan that repeats an empty string `2^63 - 1` times no longer hangs it ([#2278](https://github.com/AlexanderNenninger/substrait-lean/issues/2278)).

### A `file:` URI on another host is no local path outside Windows

On Linux and macOS, `file://otherhost/x` was read as the local file `/x`. Such a URI now takes the non-native read path. On Windows the host is a UNC share as before, and `file:///x` and `file://localhost/x` read as before ([#183](https://github.com/AlexanderNenninger/substrait-lean/issues/183), [#2306](https://github.com/AlexanderNenninger/substrait-lean/pull/2306)).

### A cast to a type that holds a struct is refused

A cast whose target is a struct, or a list of structs, is refused: the model carries no field names, so a target with the same field kinds in another order read as the identity, where DuckDB and Polars pair a struct cast's fields by name and Spark by position. The proper pairing follows ([#2376](https://github.com/AlexanderNenninger/substrait-lean/issues/2376)).

### Polars's double sums are proved, as the streaming engine adds them

Polars's profile states its double `SUM` and `AVG` as the streaming engine
computes them, sequential per group and pairwise per morsel
(`polars-sum-float-streaming`). Kahan's compensated sum is the in-memory
engine's, which sverify refuses, and it left the profile
([#2411](https://github.com/AlexanderNenninger/substrait-lean/issues/2411)).
A postcondition that holds on the reference's sum and keeps its sign is now
proved on Polars, as on DuckDB and Spark, where it was tested: five catalogue
queries (clickbench q09, q13, q37 and q42, and h2o-groupby q1) run on Polars
with proved evidence.

### `sverify-dbt` reads past a column list that names no columns

A `unique_combination_of_columns` test whose `combination_of_columns` holds a null, or is a bare string, made `sverify-dbt check` fail with a `TypeError` for the whole project. Such a test is now not checked, with the reason "its columns are no list of column names", and the project's other tests are checked as before. dbt itself fails such a test ([#2414](https://github.com/AlexanderNenninger/substrait-lean/issues/2414)).

### A Flight source refuses a log that restarted

A `FlightLog` that restarted numbers its batches from 1 again, and a `FlightSource` took it for the log its cursor was read from and skipped every new batch numbered up to the cursor. The log now has an identity (`FlightLog.id`, the `log` key of the stream's schema metadata), the cursor records it, and `read`, `restore` and the audit raise an error naming both logs when they differ; reading the log again is your choice, by starting the node on a new sink. Cursors recorded before this release name no log, so existing Flight cursors refuse once after the upgrade: a job with an old sink and a `FlightLog` server sees the error, and starts the node on a new sink to read the log again. `FlightLog` gains the public `id`; a Flight server of another make that names no log is read as before ([#2426](https://github.com/AlexanderNenninger/substrait-lean/issues/2426)).

### Secrets and Flight: values read as written, errors that say what is wrong

- A `KEY=value` secret file loses only one pair of matching quotes around a value, so `PASSWORD=abc'` reads as `abc'` ([#2429](https://github.com/AlexanderNenninger/substrait-lean/issues/2429)).
- A JSON field that is not a string reads as its JSON: `true`, `null`, `{"a": 1}`. This applies to `file:` secrets and to OpenBao and Vault ([#2429](https://github.com/AlexanderNenninger/substrait-lean/issues/2429)).
- `azure-kv:` takes a vault's URL as well as its name, as in `azure-kv:https://myvault.vault.azure.net/lake` ([#2433](https://github.com/AlexanderNenninger/substrait-lean/issues/2433)).
- A misconfigured secrets backend says what is wrong, such as `[secrets.bao]: unexpected keyword argument 'adress'`, and a `names` table without `ref` says so ([#2428](https://github.com/AlexanderNenninger/substrait-lean/issues/2428)).
- `FlightLog` refuses a ticket whose values have the wrong type with the ticket's shape, and no longer answers with a server traceback ([#2427](https://github.com/AlexanderNenninger/substrait-lean/issues/2427)).

### A double→integer cast in `to_substrait` now carries ST-6's shim or assumption

Substrait leaves open how a cast of a double or a decimal to an integer rounds ([ST-6](upstream/bugs/ST-6.json)), and `to_substrait` exported such a cast as exact. The cast now reads `float_to_int`: `shims="apply"` truncates first (`floor` for `x >= 0`, `ceil` otherwise, then the cast), `"annotate"` ships ST-6's assumption, and `"refuse"` refuses. Under `semantics="substrait"` such a plan is no longer proved ([#2438](https://github.com/AlexanderNenninger/substrait-lean/issues/2438)).

### `try_cast` of a double to an integer is proved again on every engine

Each engine's table now states its double or decimal to integer cast
(`float_to_int` at `cast.num`, ruling 273): Polars and Spark truncate natively,
and DuckDB's cast rounds, so its lowering writes `trunc` first, a shim. The
route of `try_cast` goes back from tested to proved on DuckDB, Polars and Spark
([#2438](https://github.com/AlexanderNenninger/substrait-lean/issues/2438)).

### `to_substrait` exports `min` and `max` of values that are not lists

The default `to_substrait()` refused every `min` and `max`, even of an integer column, naming `list_null_order`: where a NULL element sorts inside a list. That option now matters only where a value of the plan may be a list, so `min` and `max` of integers, doubles and strings export, and of lists still depend on it ([#2439](https://github.com/AlexanderNenninger/substrait-lean/issues/2439)).

### A sink refuses a commit over a state read from another source

Two nodes that shared a sink and an `app_id` could read different sources under one name, and a source with no table id (a Flight source) left only its versions to tell them apart: the second writer skipped or replaced the other's rows without a word. The contract now records what identifies such a source (`fingerprints`, an optional key of the sink's contract record; a Flight source's is its server and table), and a commit over a state with another fingerprint raises an error naming both sources. A record written before this release has none and is not compared ([#2441](https://github.com/AlexanderNenninger/substrait-lean/issues/2441)).

### OpenLineage: `read` takes a file holding one event over several lines

`sverify.openlineage.read` reads a JSON file holding one event written over several lines, as `jq .` or Marquez's UI save it. It used to fail with a `JSONDecodeError` ([#2447](https://github.com/AlexanderNenninger/substrait-lean/issues/2447)).

### `Upstream.schema` reads Spark's nested types as Spark means them

A `schema` facet's `struct<…>`, `array<…>` and `map<…>` now read Spark's type names inside them as Spark's, so `struct<a:int>` is `struct<a: int32>` and `timestamp` inside a struct is `timestamp('UTC')`, the types the Spark job wrote. A malformed nested type is `unknown`. Recent type names are cached ([#2448](https://github.com/AlexanderNenninger/substrait-lean/issues/2448)).

### `strpos` and `contains` on long strings run in linear time

The checker searched a string for a needle by testing every position, up to `n · m` comparisons. A long, almost-matching needle took DuckDB's `test_contains_long_almost_matching_needle` past the replay's 120 s watchdog. The search now rolls a hash over the string and compares characters only where the hash matches, proved equal to the reference's search (`Text.Find.findFrom_eq_fast`). That replay file takes 6 s, and `strpos`, `contains`, `instr` and `position` on long strings stop being quadratic in `verify` (#2497).

### The replay skips queries DuckDB's time limit interrupts

The DuckDB replay (`sverify_dev.slt`) skips a query that DuckDB stops with `max_execution_time` ("Query exceeded maximum execution time"): the time limit is an outcome no model states. `function/string/test_levenshtein_interrupt.test` no longer runs Lean into the checker's watchdog, and queries that finish under the limit are replayed as before ([#2498](https://github.com/AlexanderNenninger/substrait-lean/issues/2498)).

### Polars refuses a variance beside a list in one grouping

On Polars, a grouping that holds a list-computed measure (`ARRAY_AGG` and the
like) runs on the in-memory engine. Its `VAR_*` and `STDDEV_*` then use the
in-memory algorithm, not the one the Polars profile states and proves the
bound for. The translation to Polars now refuses such a grouping, as it does
for a double `SUM` or `AVG`
([#2507](https://github.com/AlexanderNenninger/substrait-lean/issues/2507)).
The plan still runs on the other engines. On Polars, compute the list and
the statistic in separate groupings.

### A LEFT JOIN on a declared foreign key keeps the right side's non-NULLs

Where `sv.references` (or a dbt `relationships` test, which sverify-dbt reads as one) says every left row of a `LEFT JOIN` has a match, the proofs read the join as an inner join: the columns of the right side are as non-NULL as they are on their own, for example a `SUM` over a group of a non-NULL column. The report names the step ("left join on a foreign key, under references …"); without the reference, the column stays unproved and the report proposes `sv.references`. The plan that runs stays the LEFT JOIN. On jaffle_shop with the declared relationship, the five `orders` amount tests are proved: 19 of the project's 20 tests, up from 14 ([#2512](https://github.com/AlexanderNenninger/substrait-lean/issues/2512)).

### A cast of a double to a decimal reads `decimal_rescale`, and `to_substrait` carries ST-8's assumption or refuses

Substrait leaves open both which value a cast of a double to a decimal rounds and how ([ST-8](upstream/bugs/ST-8.json)): DuckDB and Polars round the double product `x · 10^s`, half away from zero and half to even, and Spark's native cast rounds the double's shortest decimal text (`1.005` to `DECIMAL(3,2)` is 1.01 there). The cast now reads `decimal_rescale`, and Polars's and Spark's profiles state their own casts, so the generated lowerings no longer write the native cast on those engines. `to_substrait` with `shims="apply"` refuses such a cast, `"annotate"` ships the assumption that the consumer rounds the double product half away from zero, and `"refuse"` refuses ([#2523](https://github.com/AlexanderNenninger/substrait-lean/issues/2523)). The values sverify writes and runs are unchanged.

### Refusals name the open issue

A refusal of a function that Polars's or Spark's writer does not run yet now
names [#2540](https://github.com/AlexanderNenninger/substrait-lean/issues/2540),
the open issue for that work, where it named #271, which is closed. Snowflake's
refusals say that its profile is out of tree. Every such refusal still ends with
its exit, `run it with engine='duckdb'`.

### `exp`, `sqrt` and the trigonometric functions route to Spark

`pow_one_inf` belongs to `power` alone (D40), but sat on the group of every elementary function, so Spark's refusal of it refused `sqrt`, `exp`, `sin` and the rest. The group `fp.elem` is split into `fp.pow` (`power`), `fp.atan2` (`atan2`) and `fp.elem` (the unary functions) (ruling 163). `sqrt`, `exp`, `sin`, `cos`, `tan`, `asin`, `acos` and `atan` of doubles now route to Spark with the bounds of [#1818](https://github.com/AlexanderNenninger/substrait-lean/pull/1818); `power` and `atan2` stay refused there, each naming its own group. Reports for plans with a unary function no longer list `pow_one_inf` among their options, on any engine. No reference value or allowed set changes.

### Polars's lowering is generated and proved

Polars now has a generated lowering, as DuckDB has: each function Polars
computes its own way gets a template, proved to give the reference's value
under Polars's profile (`Lowering.polars_exact`,
[#271](https://github.com/AlexanderNenninger/substrait-lean/issues/271)).
Integer `//` and `%` truncate from Polars's floored ones, `round` and `ceil`
give `0.0` for a negative value that rounds to zero, and `%` of doubles is
refused. Polars's `rounding`, `pow_one_inf`, `negative_start` and
`case_sensitivity` rows, and DuckDB's `round_zero_sign` and `pow_one_inf`
rows, are now proved. `Profile.polars`, which `semantics="polars"` will
verify under, states Polars's `-0.0` from `round` and `ceil`. The translation
to Polars still writes these functions by hand, and a test checks that it
agrees with the table.

### Polars runs its generated lowering

The translation to Polars now writes integer `//` and `%`, `round` and `ceil`
from the generated lowering table (`sverify_polars.lowering`), the templates
`Lowering.polars_exact` proves
([#271](https://github.com/AlexanderNenninger/substrait-lean/issues/271)). The
hand-written shims `int_div_trunc` and `int_mod_trunc` are gone. `round` and
`ceil` of a negative value that rounds to zero now give `0.0` on Polars, as the
reference does, where they gave `-0.0`; the two are one value for every
comparison sverify makes. Polars's `division_type` and `round_zero_sign` rows
are proved by `Lowering.polars_exact`.

### Spark runs lists

Spark now runs `unnest()`, list literals, list elements and lengths, and an unordered `collect()`
([#271](https://github.com/AlexanderNenninger/substrait-lean/issues/271)): `posexplode` in a lateral
subquery, `array`, `try_element_at`, `cardinality` and `collect_list`, which gives NULL where the
reference does for no values. An ordered `collect()` stays refused, since `collect_list` has no
`ORDER BY`.

### Spark runs its generated lowering

The translation to Spark writes double arithmetic, the elementary functions,
`floor`, `ceil`, `date_add` and the shifts from Spark's generated lowering
table, whose templates Lean proves
([#271](https://github.com/AlexanderNenninger/substrait-lean/issues/271)).
The hand-written model of what the writer computes (`Profile.sparkWritten`) is
gone. Spark's soundness now holds on the plan the table lowers, in two
branches: with its guards dropped for a plan without IEEE division, and with
every guard kept where Spark does not raise. More Spark routes are proved
where they were tested, among them integer division, `mod`, the string
matches and the date parts, and 15 rows of Spark's table cite a theorem where
they tracked #271.

### Spark runs the logarithms of doubles

Spark now runs `ln`, `log10`, `log2` and `log(b, x)` of doubles natively ([#271](https://github.com/AlexanderNenninger/substrait-lean/issues/271)).
Its values are Java's, within 1 ulp of the exact result by its source
(spark-ulp-libm), and the plan's float bound adds each function's distance
from libm's value per call. `exp`, `sin`, `cos`, `tan`, `asin`, `acos` and `atan` have their bounds
and writer too, but `sverify.verify` still refuses them on Spark, as it does `sqrt`: their group
reads `pow_one_inf`, which Spark refuses. `sin`, `cos` and `tan` are bounded up to 2²⁰. `power` and
`atan2` stay refused. The bounds of Polars's `log10`, `log2` and `log(b, x)` and DuckDB's
`log(b, x)` are restated as the sum of both distances, so they are wider.

### A decimal cast to a smaller scale in `to_substrait` now carries ST-8's assumption or refuses

Substrait leaves open how a cast of a decimal to a smaller scale rounds ([ST-8](upstream/bugs/ST-8.json)), and `to_substrait` exported such a cast as exact in every mode. The cast now reads `decimal_rescale`: `shims="apply"` refuses it, since ST-8 has no rewrite, `"annotate"` ships ST-8's assumption, and `"refuse"` refuses ([#2504](https://github.com/AlexanderNenninger/substrait-lean/issues/2504)). A plan whose decimals keep every digit (sums, products, casts to a larger scale) exports as before.

### A `MIN` or `MAX` of doubles in `to_substrait` is no longer reported as shimmed

ST-4's shim rewrites comparisons, grouping keys and sort keys of doubles, and no aggregate, yet `shims="apply"` reported a `MIN`, `MAX` or quantile of doubles as shimmed: a consumer whose `MAX` skips NaN gave another value. `"apply"` now refuses such a plan, `"annotate"` ships ST-4's assumption, and `"refuse"` refuses ([ST-4](upstream/bugs/ST-4.json), [#2505](https://github.com/AlexanderNenninger/substrait-lean/issues/2505)).

### SQL lift: named `WINDOW`, `any_value` and `DATE ± INTEGER`

The DuckDB SQL lift reads `WINDOW w AS (…)` with `OVER w` and `OVER (w ORDER BY …)`, `any_value(x)` (a non-NULL value of the group, reported as the engine's choice) and `DATE ± <integer constant>` (a DATE). `arg_min_null`, `bitstring_agg` and `histogram_exact` are refused with the reason and [#326](https://github.com/AlexanderNenninger/substrait-lean/issues/326); `DATE ± <integer column>` and `DISTINCT ON` stay refused with their rewrite ([#319](https://github.com/AlexanderNenninger/substrait-lean/issues/319)).

### `range` and `generate_series` as inputs, and built-in schema names

`FROM range(a, b[, step])`, `generate_series(…)` and `UNNEST(generate_series(…))` with constant integer, date or timestamp bounds are lifted as the rows they list (at most 10,000), so a date spine verifies (#321). A call qualified by its built-in schema (`main.lower(x)`, `pg_catalog.lower(x)`) reads as the bare function (#328).

### Refused: a sample of a series, and a percent limit

`TABLESAMPLE` on `range()` or `generate_series()` is refused. `LIMIT n PERCENT` and `LIMIT … WITH TIES` are refused on every source, tables included: the lift read a percent limit as a row count, a wrong result that tables accepted until now (#321).

### `CAST(decimal AS integer)` and scale-reducing decimal casts in DuckDB SQL

The SQL lift reads `CAST(dec AS BIGINT)` as DuckDB does, rounding half away from zero (the rescale to scale 0, then the exact cast), under `semantics="reference"` and `"duckdb"`. `CAST(dec AS DECIMAL(p, s))` to a smaller scale lifts too. The double case stays refused until the rounding cast lands (#322).

### The SQL lift reads `CAST(double AS BIGINT)` as DuckDB's rounding

`sv.verify` of DuckDB SQL lifts `CAST(x AS BIGINT)` of a double, under both `semantics`, as the cast of the half-to-even round, which is what DuckDB computes ([#322](https://github.com/AlexanderNenninger/substrait-lean/issues/322), D55). A plan's `round(x, rounding: TIE_TO_EVEN)` at zero digits is read and written on DuckDB, Polars and Spark. Casts of a double to narrower integers stay refused, with the spelling that lifts.

### Second and millisecond timestamps

Columns of `timestamp(0)` and `timestamp(3)` (Arrow `timestamp[s]` and `timestamp[ms]`) are now read as microseconds, exactly (D61, [#323](https://github.com/AlexanderNenninger/substrait-lean/issues/323)). Results are `timestamp(6)`. A cast to `timestamp(0)` or `timestamp(3)` floors on the timeline, as `date_trunc` does.

### Nanosecond timestamp columns are read

A `timestamp[ns]` column, the unit Parquet and pandas often carry, is read
with every digit on DuckDB and Polars. Sverify compares it with other
nanosecond timestamps, orders, groups and joins on it, counts it and takes its
`MIN` and `MAX`. Nanoseconds reach 1677-09-21 to 2262-04-11. A calendar
function, interval arithmetic, a cast, or a microsecond timestamp or literal in
the same comparison is refused, and the message says so. Spark holds
microseconds only and refuses the column
([#323](https://github.com/AlexanderNenninger/substrait-lean/issues/323)).

### The SQL lift reads `list_append`, `list_prepend`, `flatten`, `list_first` and `list_last`

DuckDB SQL with `list_append(l, x)`, `list_prepend(x, l)` (and their `array_` names), `flatten(l)`, `list_first(l)` and `list_last(l)` lifts (part of [#327](https://github.com/AlexanderNenninger/substrait-lean/issues/327)). A NULL list is empty for an append and a prepend and a NULL value is an element, as in DuckDB; `list_first` and `list_last` are NULL for an empty or NULL list.

### The SQL lift refuses what DuckDB refuses for `if` and `iff`

DuckDB SQL with a two-argument `if(condition, value)` is refused, as DuckDB's binder does; the lift had read it as a `CASE` without `ELSE` (part of [#328](https://github.com/AlexanderNenninger/substrait-lean/issues/328)). `iff`, which DuckDB 2.0 does not have, stays refused as an unknown function. Tests check `if` (also schema-qualified) and `arbitrary` against DuckDB.

### The SQL lift reads `ascii`, `levenshtein`, `if` and `arbitrary`

DuckDB SQL with `ascii(s)`, `levenshtein(s, t)`, `if(c, a, b)` and `arbitrary(x)` lifts (part of [#328](https://github.com/AlexanderNenninger/substrait-lean/issues/328)). `ascii` and `levenshtein` are the model's functions, which agree with DuckDB on ASCII text and raise on other text as the reference does (D43). `if(c, a, b)` is the `CASE` it abbreviates, and `arbitrary` is DuckDB's other name of `first`.

### The SQL lift reads a qualified call as DuckDB does

The lift reads `main.lower(x)` and `system.main.lower(x)` as `lower(x)`, as
DuckDB does, and refuses `pg_catalog.lower(x)`, `memory.main.lower(x)` and
`system.pg_catalog.lower(x)`, which DuckDB refuses with a binder error. `len`
and `substr` lift as `length` and `substring`, tested against DuckDB (#328).

### DuckDB's SUM and AVG of doubles with both infinities are no domain error

Under `semantics="duckdb"`, a `SUM` or `AVG` of doubles holding `+∞` and `-∞`
is NaN, as DuckDB computes it, and `verify` no longer reports a domain error
for it ([#341](https://github.com/AlexanderNenninger/substrait-lean/issues/341)).
The generated lift writes the aggregate as a sum that never sees `+∞` or NaN
and the largest and smallest value, finished by a `CASE` that gives NaN or
`+∞` where they say so; Lean proves it equals `SUM` or `AVG` of the values,
and that none of its measures has a domain error. Under the reference semantics the
aggregate and its domain error are unchanged. The written SQL has three
aggregates where DuckDB's has one, until the generated lowering folds the
pattern back (#271).

### The margin check reads DuckDB's finish of `SUM` and `AVG`

Under `semantics="duckdb"`, a threshold on a double `SUM` or `AVG` that DuckDB
finishes with a `CASE` (NaN, `+∞` or the sum) has the margin check again. The
`CASE`'s conditions must compare a key, a count, an integer sum, a minimum or a
maximum with a constant, combined with `and` and `not`; a condition that reads a
variance, a quantile or another measure the engines compute differently has no
check (#341, #929).

### Correlated `EXISTS` and `NOT EXISTS` lift

A correlated `[NOT] EXISTS` that is a conjunct of `WHERE` lifts as a semi (anti) join of the outer relation
with the subquery's `FROM`, on the conjuncts that read the outer query's columns; the others filter the
subquery's side. Names resolve innermost first. The shapes that stay refused name what to write: a `GROUP BY`,
`HAVING`, `DISTINCT`, `ORDER BY`, `LIMIT` or a computed select list in the subquery, an `EXISTS` under
`OR`, `CASE` or `NOT (… AND …)` or in the select list, an outer reference in a join's `ON` or in a nested
subquery. Correlated `IN` and `NOT IN` follow
([#345](https://github.com/AlexanderNenninger/substrait-lean/issues/345), [#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608)).

### Correlated `IN` and `NOT IN` lift

`x [NOT] IN (SELECT k FROM r WHERE …)` that reads the outer query's columns, as a conjunct of `WHERE`, lifts as a
semi (anti) join. `IN` is a semi join on `x = k AND p`; `NOT IN` an anti join on
`p AND (x = k OR x IS NULL OR k IS NULL)`, so a NULL needle or a NULL in the subquery's column keeps SQL's three-valued
answer (a row stays only if no row of the subquery with `p` TRUE equals `x` or makes the comparison NULL; an empty
result keeps it, also for a NULL `x`). The subquery's shapes are those of correlated `EXISTS`; one that reads the
outer query in its select list, returns two columns or sits under `OR` or in the select list is refused by name
([#345](https://github.com/AlexanderNenninger/substrait-lean/issues/345), [#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608)).

### Casts of booleans and dates to VARCHAR

`CAST(b AS VARCHAR)` of a boolean gives `true` or `false`, and of a date gives `YYYY-MM-DD`, in Ibis and in DuckDB SQL, with constants folded ([#346](https://github.com/AlexanderNenninger/substrait-lean/issues/346)). Polars refuses the date cast, since it has no cast from a date to a timestamp ([#271](https://github.com/AlexanderNenninger/substrait-lean/issues/271)). Casts of timestamps and decimals to strings stay refused until their text is decided.

### Casts of decimals to VARCHAR

`CAST(x AS VARCHAR)` of a `DECIMAL(p, s)` now verifies and runs on DuckDB, Polars and Spark: `-` for a negative value, an integer part of at least one digit, then `.` and exactly `s` digits (`0.500`, `-0.05`). A `DECIMAL(p, p)` on DuckDB is widened by one digit first, because DuckDB prints it without the integer part; at `DECIMAL(38, 38)` the report refuses DuckDB and names a cast to `DECIMAL(38, 37)` as the way through. A lifted `CAST(DECIMAL(p, p) AS VARCHAR)` is refused too. Casts of timestamps to VARCHAR stay refused until [#323](https://github.com/AlexanderNenninger/substrait-lean/issues/323); the message names `strftime` with an explicit format ([#346](https://github.com/AlexanderNenninger/substrait-lean/issues/346)).

### The SQL lift reads `time_bucket`

DuckDB SQL with `time_bucket(width, ts[, origin])` lifts for a constant width of days or less (part of [#347](https://github.com/AlexanderNenninger/substrait-lean/issues/347)). The buckets count from DuckDB's default origin (2000-01-03), a constant timestamp origin, or the default plus a constant interval, and agree with DuckDB on negative and NULL timestamps. A width in months, a `DATE` argument and a computed origin are refused. A call spelled `date_bin`, which DuckDB 2.0.0 does not have, is refused.

### The SQL lift reads `time_bucket` by months and of a DATE

DuckDB SQL with `time_bucket(width, ts[, origin])` now lifts for a constant width in months or years, and for a `DATE` argument (part of [#347](https://github.com/AlexanderNenninger/substrait-lean/issues/347)). A month width counts from the origin's month (default 2000-01) and returns the first of the bucket's first month; a `DATE` with a width of whole days or months stays a `DATE`, unless the origin is a timestamp. A year before 1 or after 9999 raises where DuckDB goes below year 1. A width mixing months and days, a sub-day width of a `DATE`, and an interval origin of a month width are refused.

### Timestamp delta verifies

`ts.delta(other, unit)` for microsecond, millisecond, second, minute, hour and day counts the unit boundaries crossed ([D58](decisions.md#d58-a-timestamps-delta-counts-the-unit-boundaries-crossed)), as DuckDB's `date_diff` does. It runs on DuckDB; other engines refuse it with "see #271". Week, month, quarter, year and nanosecond stay refused ([#60](https://github.com/AlexanderNenninger/substrait-lean/issues/60)).

### A timestamp plus a column's interval verifies

`ts + col.as_interval("h")` (a count of days or less, from a column) is accepted for a timestamp, as it already was for a date, and runs on DuckDB. Other engines refuse it with "see #271" until their writers are lowered ([#60](https://github.com/AlexanderNenninger/substrait-lean/issues/60)).

### The reported float bounds are computed exactly

The checker evaluates the bounds behind `Report.epsilon` in exact rational
arithmetic, with square roots rounded outward and each bound written as a
decimal at least the bound
([#660](https://github.com/AlexanderNenninger/substrait-lean/issues/660)).
The `1 + 2⁻⁴⁰` factor that covered an evaluation in doubles, an unproved
step, is gone, so the bounds are slightly tighter in their last digits.
Verdicts do not change.

### Every condition verify cannot read is named at once

`verify` reads every `requires` and `ensures` condition before it proves
anything. If some cannot be read (an unknown column, SQL the lift does not
read, a construct outside the model), it raises one
`sverify.errors.ConditionError` (an `UnsupportedError`) whose `.errors` maps
each such condition's label to its own refusal; the query is not refused
([#699](https://github.com/AlexanderNenninger/substrait-lean/issues/699)).

An Ibis condition that does not type-check, or names a column the table lacks, raised
`TypeError` or `AttributeError` before and now raises `ConditionError`, a
`ValueError`: `except TypeError` around `verify` no longer catches it.

### A refusal names its construct as data

`UnsupportedError` carries `construct` (`"function md5"` for a function,
otherwise SQL keywords in upper case such as `"WITH RECURSIVE"`) and `sql` (the
fragment the SQL lift refused; None for the Ibis producer), keyword-only and
None where a refusal sets none. The text of the error is unchanged. The Ibis
aggregates set `construct` first; the other refusals of the lift and the
producer follow
([#700](https://github.com/AlexanderNenninger/substrait-lean/issues/700)).

### Qualified table names in `tables`

`verify`'s `tables` keys may be qualified (`"shop.main.orders"`, `"main.orders"`). A query's reference matches a key as DuckDB resolves names (catalog, schema, table, with the defaults `memory` and `main`), and the same table name in two schemas stays two inputs. A name outside the inputs is refused with the key to add (#706).

### assert_contract takes the Ibis table a transform returned; SARIF results carry fixes

`sverify.testing.assert_contract` and `assert_engines_agree` take the Ibis table a contracted transform returns on Ibis tables (`assert_contract(paid(orders))`), as well as a node; `data=` gives the rows of the tables it reads, as Arrow tables, dicts or tuples ([#711](https://github.com/AlexanderNenninger/substrait-lean/issues/711)). Checking the test data and the output evaluates a table's Ibis conditions in one query.

`sverify check --format sarif`: a transform's first `needs` result carries a SARIF fix, the edits `check --fix` makes to its `requires=` ([#793](https://github.com/AlexanderNenninger/substrait-lean/issues/793)).

### Spark runs an AVG of decimals

A plan with an `AVG` of a `DECIMAL` (or Ibis's decimal division by an integer) now runs on Spark, where it was refused. Sverify writes the exact quotient at the reference's scale, rounded half away from zero; Spark's own `/` rounds once at a scale of its own first (spark-decimal-arith). A result past 12 decimal places, past 32 integer digits, or of 38 digits with more than 6 decimal places stays refused, with a cast to fewer digits as the way out ([#739](https://github.com/AlexanderNenninger/substrait-lean/issues/739)).

### Spark's refusal of a time of day names the setting

A plan with a time of day (`TIME`) refused on Spark now says why: Spark 4.3 reads `TIME` only with `spark.sql.timeType.enabled` on (spark-time-type). The old message said `TIME` needed Spark 4.1 and named the internal kind `tod` ([#739](https://github.com/AlexanderNenninger/substrait-lean/issues/739)).

### `to_substrait()` exports ordering comparisons of doubles (#741)

`<`, `<=`, `>`, `>=` and `between` on doubles are written with NaN greatest and
the two zeros one (ST-4), as equality, sort keys and grouping keys already were.
`t.filter(t.w > 1.0)` no longer refuses the export.

### The guide is split into one page per task

The guide page is gone. The how-to material is `docs/tasks.md`, now an index, and one page per task (`docs/how-to-contracts.md`, `how-to-guards.md`, `how-to-bounds.md`, `how-to-command-line.md`, `how-to-nodes.md`, `how-to-quarantine.md`, `how-to-table-formats.md`, `how-to-credentials.md`, `how-to-openlineage.md`, `how-to-time-buckets.md`, `how-to-engines-and-sql.md`, `how-to-export.md`, `how-to-production.md`, `how-to-install.md`). `python/README.md` is the short entry: what sverify does, one example, install and links; what the checker proves is in `docs/what-sverify-proves.md` and the status in `docs/stability.md`. `test_readme.py` fails a tutorial or how-to page over 600 lines ([#753](https://github.com/AlexanderNenninger/substrait-lean/issues/753)).

### Opposing pairs in three reference pages

`docs/reference-semantics.md`, `docs/engine-profiles.md` and `docs/optimizations.md` state nine claims without an "X, not Y" pair or an "instead of" ([#754](https://github.com/AlexanderNenninger/substrait-lean/issues/754)). Every fact, identifier, link and number stays.

### sverify check --against-sink: contract drift

`sverify check <file>[:<node>] --against-sink` compares each stored node's contract with the one its sink last committed. A committed promise the node no longer proves (a NOT NULL column, a CHECK, a unique key) is a `contract_weakened` finding at error level, so the check exits 1; a reworded CHECK the node still proves, a smaller key, and a condition inserted before the others are no drift. A changed plan or profile is a `plan_changed` note. The JSON gains `drift`, per node, with what was weakened and added. Without the flag `check` opens no sink ([#769](https://github.com/AlexanderNenninger/substrait-lean/issues/769)).

### A GitHub Action for `sverify check`

`actions/check/` is a composite action that installs `sverify`, runs `sverify check --format sarif` on each target with the default 30 s timeout, merges the logs into one SARIF run and uploads it to code scanning (part of [#770](https://github.com/AlexanderNenninger/substrait-lean/issues/770), item 1). Its job exits with the worst code of the targets', and the `action` job of CI tests it on two example pipelines, one proved and one not, with the PyPI release and with the checkout. `require-proved` needs sverify 0.9.0 and says so. [Checking without running](../docs/how-to-command-line.md#in-github-actions) says how to use it.

### A status page per pipeline in the pipeline template

The pipeline template's catalog now has a phone-friendly status page for each pipeline, `status-<file>.html`. It shows the last refresh (with a link to its run), the rows each node wrote and stores, the contract the check proved, and the next scheduled refresh, read from `refresh.yml`'s schedule. The existing `pages` workflow publishes it with the catalog ([#771](https://github.com/AlexanderNenninger/substrait-lean/issues/771)).

### An AWS session reports its own scope

`Storage` fills `reads` and `writes` from the session when they are not declared: with `boto3` installed, sverify asks STS who the session is, reads the `GetObject` and `PutObject` grants of that role's or user's policies and keeps the prefixes, once per credential. `sverify check` then warns with `[scope]` about a sink outside `staging/` without a `writes=` declaration. A `Deny`, a condition or a pattern that is not a prefix leaves the scope unknown ([#778](https://github.com/AlexanderNenninger/substrait-lean/issues/778)).

### One error for running out of memory

`sverify.errors.MemoryLimitError` (code `memory_limit`, a `MemoryError`) is raised when a step runs out of the memory allowed it: the checker past `SVERIFY_CHECKER_MEMORY_MB` during a proof, or DuckDB past its `memory_limit` (`SVERIFY_MEMORY_LIMIT`, `--memory-limit`) during a run or a refresh, which then commits nothing. `.stage`, `.limit` and `.setting` say which. The command line exits 5 with code `memory` for both; a checker over its cap exited 6 (then the error code) before. Sverify sets no memory default of its own, and the limit does not reach Polars; with `--engine polars` the command says so ([#783](https://github.com/AlexanderNenninger/substrait-lean/issues/783)).

Report text prints a large double constant as Python writes it (`value * 1e+302`), not its 303 digits, and the pipeline template's check loop names the two `overflow` cases `--fix` cannot write a bound for ([#885](https://github.com/AlexanderNenninger/substrait-lean/issues/885)).

### sverify-dbt reads mutually_exclusive_ranges

sverify-dbt reads `dbt_utils.mutually_exclusive_ranges` as `sv.non_overlapping`, on plain columns and with an open end written `coalesce(valid_to, L)` when another test keeps every start before `L`. The shop's point-in-time join `orders_with_city` now proves `unique(order_id)` ([#814](https://github.com/AlexanderNenninger/substrait-lean/issues/814)).

### `sv.non_overlapping`: keys through a point-in-time join

`sv.non_overlapping(lo, hi, by=...)` in `requires` states that a table's validity ranges `[lo, hi)` do not overlap per `by`, as in a type-2 dimension. A left or inner join that equates the `by` columns and tests `lo <= x` and `x < hi` (or `hi IS NULL OR x < hi`) then gives each left row at most one partner, and the left side's keys stay keys of the join: the shop's `orders_with_city` proves `unique(order_id)` from the orders' key. The data check is one window query over the ranges ordered by start. Closed ends (`x <= hi`) have no rule. Incremental views refuse it, as they do `rows_per`.

### Sorts by a double on DuckDB and Spark

The SQL Sverify writes for DuckDB and Spark sorts by a double column itself. It no longer adds a key that ranks NaN apart, since both engines already order NaN above `+inf` as the reference does (#824).

### Engines from plugin packages run by name, with their secrets by reference

`sverify.engines.run(con, plan, "<engine>")` runs a plan on any engine an installed package registers (`sverify.profiles`, `ProfilePlugin.runner`). An engine's runner that needs credentials declares them (`ProfilePlugin.credentials`): each run hands it `sverify.io.Secret` references, resolved by the configured resolver (#775), never values, and `run(credentials={...})` points one at another secret. A refresh on a plugin engine that keeps no pipeline state is refused by the engine's name, with the engines that have one and the one-shot run in the message. `PLUGIN_API` is 5: engine packages need the same release.

### sverify-dbt checked against dbt packages' own projects

`python -m sverify_dbt.replay` builds the integration projects of dbt-utils
1.4.1 and dbt-expectations 0.10.10 with dbt on DuckDB and checks them with
sverify-dbt, test by test, beside dbt's own result. No proved test fails in
dbt's run. The ledgers in `dbt/replay/` name an issue or a design reason for
every test sverify-dbt does not check; CI's `dbt` job replays them and warns
on a change ([#859](https://github.com/AlexanderNenninger/substrait-lean/issues/859)).

### An integer cast to a timestamp in Ibis means seconds

Ibis reads `t.i.cast("timestamp")` as seconds since the epoch, as its DuckDB
backend's `to_timestamp` does; sverify read microseconds, so it proved and
ran a plan whose meaning differed from Ibis's. Sverify now reads seconds,
as `as_timestamp("s")`, and refuses `try_cast` and a time zone there
([#860](https://github.com/AlexanderNenninger/substrait-lean/issues/860)).

### Ibis's own tests replayed through sverify

`sverify_dev.ibis_replay` runs Ibis 12.0.0's backend tests on DuckDB and
verifies and runs every expression they execute through sverify, against
Ibis's own rows: 431 tests agree, none disagree, and each of the 594 refused
names its issue or why it is refused by design
([#860](https://github.com/AlexanderNenninger/substrait-lean/issues/860)).
The replay found two bugs. Ibis's cast of an integer to a timestamp reads
seconds since the epoch, where sverify read microseconds (fixed in its own
change). A run refused a table with a float32 column the query never reads
when it checked a precondition; the check now reads only the columns the
preconditions read, as SQLGlot finds them.

### Exported plans pass Substrait's validator

`report.to_substrait()` writes plans `substrait-validator` accepts: a
projection that only reorders columns becomes its input's output mapping, a
typed NULL is nullable, a constant table's values have its columns' types, an
`if_then`'s NULL or decimal constant takes its other branches' type, and the
plan declares the contract message it carries (`expected_type_urls`). A
precondition on a text column (`reverse` needs ASCII) no longer fails the
export, and `from_substrait` checks it again. Exports ask the checker's
transfer check once per process, about six times faster. CI validates every
coverage case and catalogue query with the validator and records the result
in a ledger ([#862](https://github.com/AlexanderNenninger/substrait-lean/issues/862)).

### ODCS's published examples read

`sverify.odcs.read` is checked against the 42 example contracts the Open Data
Contract Standard publishes for v3.2.0: 151 conditions read, every unread rule
with its reason and issue, and 95 of the schema objects export and read back
to the same conditions ([#864](https://github.com/AlexanderNenninger/substrait-lean/issues/864)).
`read` now takes a quality rule's SQL that names its object (`SELECT COUNT(*)
FROM orders WHERE …`, in any case), and leaves unread a timestamp bound with a
time zone on a column without one, which DuckDB's cast would have dropped; a
bound on a column with a time zone is cast to `TIMESTAMPTZ`.
A physical type that DuckDB reads as an array (`varchar[3]`) becomes an array
only where the logical type says `array` or says nothing; under `string` it is
a string, as ODCS's AdventureWorks example means it.

### One definition of the public API, and `sverify.types` (#886)

The public API is the names in the `__all__` of nine modules and the
members without an underscore of the classes among them
([`docs/stability.md`](stability.md#the-python-api)). The API reference
lists each of them, and `tests/test_public_api.py` holds the two equal.

- `sverify.types` is new: the types a public name returns or holds, for
  annotations and `isinstance`. These are the conditions (`Unique`, `Key`,
  `References`, `MaxRows`, `RowsPer`, `ArrivesWithin`, `Approx`,
  `PlannedCondition`), what a report holds (`Issue`, `Needed`,
  `CheckedCondition`, `Discharged`, `Counterexample`, `Observation`,
  `Within`, `Route`, `DialectDifference`), what a refresh returns (`Refresh`,
  `StageRefresh`, `RefreshReport`, `SourceRefresh`, `QuarantineReport`,
  `RetentionReport`, `Status`, `NodeStatus`, `Group`) and `SQLStep`.
  `import sverify` does not import it.
- `sverify.io` exports `Fact` and `Stored`, and `sverify.engines` exports
  `Native` (its members outside the 1.x promise for now) and `Sharded`.
- `ODCS_VERSION`, `SPEC_VERSION`, `FACET_FORMAT` and `FACET_SCHEMA_URL`
  leave their modules' `__all__`. They stay importable, and each value is in
  what sverify writes (the ODCS `apiVersion`, the events' `schemaURL`, the
  `sverify_contract` facet).
- The reference gains the condition constructors, `ContractedTransform`,
  `Verdict`, `io.FlightSource`, the credentials (`io.Secret`, `Resolver`,
  `set_resolver`, `CredentialUse`), `testing.LeanRaised`, and the errors
  and warnings it was missing.

### The deprecated names are gone

1.0 keeps no deprecation alias ([#886](https://github.com/AlexanderNenninger/substrait-lean/issues/886), part of [#2081](https://github.com/AlexanderNenninger/substrait-lean/issues/2081)). Each removal has a replacement:

- `Connection.arrow`: read a table with `con.get(name)` or `con.rows(name)`, write one with `con.put(name, table)`.
- `Connection.ibis`: `con.table(name).get_backend()` is the same Ibis backend.
- `ContractedTransform.last_report` and `SQLStep.last_report`: read `.report`.
- `DeltaSource.hi_slack` and `IcebergSource.hi_slack`: internal, no replacement.
- `sverify.errors.Unsupported` and `sverify.errors.NotIncremental`: `UnsupportedError` and `NotIncrementalError`.
- `sverify.contracts.InferredPreconditionWarning`: `sverify.errors.InferredWarning`.
- `deterministic=` of `Report.run` and `routes.choose`: `reproducible=sv.equivalent()`.
- `StaticSource(table, version)`, and `StaticSource` and `sverify.testing.source` without `name=`: write `StaticSource(table, name=..., version=...)`; `name=` is required.
- The environment variables `SVERIFY_CHECK` and `SVERIFY_SPILL_DIRECTORY`: set `SVERIFY_CHECKER` and `SVERIFY_TEMP_DIRECTORY`.

### sverify-dbt checks a model that reads an ephemeral model

dbt inlines an ephemeral model into each reader as a CTE, so the reader's compiled SQL names the ephemeral's inputs. `sverify-dbt check` now reads those inputs through the ephemeral model, transitively, instead of refusing the reader with "a hard-coded table name"; the ephemeral model itself prints a note saying which models it is inlined into (#891, 1.4).

### `sverify-dbt check` exits as `sverify check` does, and a refused model no longer fails the default gate

A model sverify cannot read (`WITH RECURSIVE`) with an enforced contract failed `--fail-on contract` on every run, and its text showed no reason. It now prints its constraints as not checked, and the gate fails only on a constraint that is not proved. The `--fail-on` levels nest: `contract` (the default), `unproved` (also any test not proved) and `refused` (all of that, and exit 3 where a model is refused). `--fail-on unproved` no longer fails on a refused model, which it did; use `refused` for that. An unreadable project is exit 2, an unsupported check 3, a broken install or an I/O error exit 8 with its message, where it was a traceback and exit 1, the code for "a contract does not hold" (#891, 1.2 and 1.3).

### `sverify check <dbt dir> --format json` works

`sverify-dbt check` takes `--format text|json` (`--json` stays as the alias), the flag `sverify check` forwards to it. For a dbt project `sverify check` prints text or JSON; `--format github`, `sarif` and `junit` stop with a usage error instead of reaching sverify-dbt's parser (#891).

### `sverify-dbt check` prints for CI and takes sverify's budgets

`sverify-dbt check --format github|sarif|junit` prints one annotation per finding on the model's file, a SARIF 2.1.0 log, or a JUnit suite per model. `--timeout` and `--memory-limit` bound the check as they do in `sverify check`, which now passes both through for a dbt project; a check past either exits 5. The time limit is off unless `--timeout` or `$SVERIFY_TIMEOUT` sets it: a project check is many models, and `sverify check`'s 30 s is per file (#891).

### sverify-dbt stops on a mismatched sverify, and warns on an older manifest

`import sverify_dbt` raises an `ImportError` naming the two versions when the installed `sverify` is not at sverify-dbt's version, instead of failing deep inside a check. `check` warns when `manifest.json` is not schema v12 (dbt-core 1.10 to 1.12), where it attaches tests by guesswork. The README's sample output is what `check` prints on `examples/shop` (every `accepted_values` test there is proved now), a test keeps it so, and `PROOF-STATUS.md` has the current counts, 23 of 26 (#891, 1.7 and 1.8).

### `sverify-dbt check --selectors` needs the whole project

`--selectors` with `--select` stops with a usage error, and `CheckResult.write_selectors` raises `ValueError` after a partial check: the selector would have replaced the proved tests of every model outside the selection, and `dbt build --exclude selector:sverify_proved` would have run them all again without a word (#891, 1.6).

### DuckDB's quantile_cont stays inside the model near whole positions

DuckDB computes the position `(n − 1)·q` of `quantile_cont` in a double, which can miss the exact position's floor or ceiling when the exact position is within `(n − 1)·2⁻⁵¹` of a whole one. In that band the written plan now takes `quantile_disc` of `q` moved by 10⁻¹⁵ toward 1/2, whose index is the nearest whole position, and raises `domain` where the neighbours are `-inf` and `+inf`. This replaces the refusal of `quantile(1/3)` (Ibis writes 16 decimals) from two values: the writer now refuses a fraction of more than 21 decimals, and a group of 10¹⁴ values or more ([#900](https://github.com/AlexanderNenninger/substrait-lean/issues/900)).

### DuckDB's quantile_cont stays inside the model at a whole position

DuckDB computes the position `(n − 1)·q` of `quantile_cont` in doubles, so where the exact position is whole and its double is not (n = 26, q = 0.28), it interpolates toward the next value: of the values 1.0 then 1e300 it gave 8.9e284 where the model says 1.0. The written plan now takes `quantile_disc` at a whole exact position, and bounds the result by the second smallest value where the lower neighbour is the first, with the guards in exact integer arithmetic ([#900](https://github.com/AlexanderNenninger/substrait-lean/issues/900)).

### DuckDB's quantile_cont is stated as what it computes, and its route is a shim

`quantile_interp`'s `LINEAR` (DuckDB's own `quantile_cont`) now takes the neighbours of its double position `(n − 1)·q` and an ulp past them where the lower neighbour is first, where it read "between the neighbours". The written plan's guards (`Dialect.quantile`) are the shim `quantile_guard`, with the precondition `(COUNT(x) − 1)·10^scale < 2^52` checked on the data, so a DuckDB `quantile_cont` route reports class `shim` where it reported `exact` (the evidence stays tested, tracked in [#900](https://github.com/AlexanderNenninger/substrait-lean/issues/900)).

### Fixed

- A node over a source that cannot restore (`from_frame`) no longer rewrites its sink when the sink's record is at a higher version of the same contents. The record's digest says the rows are the state, and the writer skips, as the model of the refresh protocol decides ([#933](https://github.com/AlexanderNenninger/substrait-lean/issues/933)).

### Decimal literals of up to 38 digits are written exactly

A decimal literal of more than 28 digits was rounded to 28 by Python's default `Decimal` context and then refused as "does not fit" its type. The scaling now runs in one context wide enough for 38 digits (`sverify._decimals.scaled`), so such a literal, a bound of `10**34 - 1` for example, verifies and compares exactly. Other places that shared the rounding (the Ibis producer's literal width, the shown bounds of a decimal) use it too.

### `lean_values` raises on filters and aggregates too

`sverify.testing.lean_values` raises `LeanRaised` where the reference raises in a filter condition, a projection or an aggregate's groups and arguments, at any depth of the plan (`substrait-check --raises`). Joins and windows are not looked into.

### `lean_values` raises where the reference raises

The internal test oracle `sverify.testing.lean_values` returns `Rel.eval`'s rows, which have a value where the reference raises (a cast that does not fit gives `NULL` or an out-of-range integer). For a projection over a `VALUES` it now raises `LeanRaised` with the error (`substrait-check --outcomes`). Other plan shapes are not checked.

### Snowflake: a `-0.0` literal keeps its sign

Snowflake's SQL writes double literals as the other writers do (the base writer's `float_lit`): a `-0.0` literal is `CAST('-0.0' AS FLOAT)` and keeps its sign (D31), where it was written `0.0`; infinities are spelt `'Infinity'`. A sign-sensitive use of the literal (`atan2(-0.0, -1.0)`) now gives the reference's value on Snowflake. The DuckDB and Polars facts on `round`, `floor` and `ceil` now state the reference's `round_zero_sign` (left open; `eval` gives `+0.0`) and `zero_sign` (`ONE_ZERO`).

### Snowflake: a regex search of the empty string

Snowflake's SQL writes a regex search as `REGEXP_COUNT(s, p) > 0` instead of `REGEXP_INSTR(s, p) > 0`, which is false on an empty string even when the pattern matches it (`^$`, `x*`), so `re_search` of `''` now gives the reference's TRUE.

### Spark no longer keeps a view for every change it merges into a state

Merging an Arrow change into a view's state on Spark registered the change as a temporary view that nothing dropped, so the Spark JVM kept the rows of every refresh until the session ended. A pipeline with large changes ran the driver out of its default 1 GB heap, and the JVM then hung instead of failing. The change now goes to Spark as a frame that no view names.

### A Polars window SUM or AVG over only `-0.0` gives `0.0`

On Polars, a window `SUM` or `AVG` whose frame holds only `-0.0` returned
`-0.0`, where the reference's correctly rounded sum of an exact zero is `0.0`.
The zero compared equal at the output, but a sign-reading function downstream
(`1 / x`, `atan2`) saw the other sign. The translation now reads the window's
result with one zero, as it already read a grouped one. DuckDB and Spark give
`0.0` natively
([#2587](https://github.com/AlexanderNenninger/substrait-lean/issues/2587)).

### Other changes

- A `rows="sequence"` postcondition on an unsorted result now names its exits: sort the result with `order_by` on a key, or state `rows="multiset"`.

- The float bounds page explains what a postcondition on a double asks of a route: a bounded column is refused with the exit `sv.approx`, an unbounded one lets a sign-only claim run and refuses a stated tolerance, and a threshold on a double refuses the plan. Notebook 05 shows the unbounded case.

- A refresh after a small change to an Arrow-fed source no longer costs a pass over its input (#1329): on DuckDB the sealed input takes the change in place, as a view's state does, and the input is moved into the store at the first load. The refused delete names its row again ("cannot delete rows from `t`: no such row ...").

- Arrow-fed sources (`StaticSource`, `sverify.io.Source`) now keep their rows in the store of the pipeline's engine, not as an Arrow table beside it (#1329): a refresh adds the change in the store, and a delete that finds no row raises "cannot delete rows from `t`: no such row" without naming the row.

- Every guard a SQL writer emits (`Dialect.raise_`) now names the `Issue` it enforces, and a test ties each written guard to an issue the checker reports for the plan. A dialect that overrides `raise_` takes the extra `issue` argument. The substring-offset guards enforce `domain`, as `Safety` reports it; Snowflake's `SUM` check enforces `sumWraps`.

- DuckDB's table states what it does at `list_null_order`: a NULL element sorts greatest, its `<` of lists is shimmed to the reference's NULL, and its MIN and MAX agree with the reference, so an integer `MAX` now transfers at DuckDB. Spark and Polars order a NULL element least; their rows wait for the option's scope to narrow to list arguments (ruling 171), because a refused row would refuse every MIN and MAX today.

- The sverify-dbt measurement page declares the suggested `not_null` on `stg_orders.customer_id` (jaffle_shop: 14 of the project's 20 tests proved) and names the four Cal-ITP models with no compiled SQL.

- Added `dbt/scripts/measure.py` and `docs/dbt-measurements.md`: sverify-dbt measured on jaffle_shop and Cal-ITP's warehouse (models read, tests proved, test queries skipped), with the column types supplied for Cal-ITP.

- The guard of `UPPER`, `LOWER`, `ILIKE`, `reverse`, `ascii`, `levenshtein` and class regexes tests one predicate (`ascii_text`), shared with the ASCII precondition the report will infer; a regular expression with `\w`, `\d`, `\s` or `\b` also raises on a vertical tab, where Rust's classes and RE2's differ (`Text.classesDiffer`).

- `UPPER`, `LOWER`, `ILIKE`, `reverse`, `ascii`, `levenshtein` and class regular expressions (`\w`, `\d`, `\s`, `\b`) on text that is not known to be ASCII are reported as the issue `non-ASCII text` (`Issue.nonAscii`, D43) and no longer proved: the report suggests the precondition that the column is ASCII (without a vertical tab for a class), and `Report.check_inputs` checks it on the data. The writers' guard raises on the same predicate as before.

  A plan with one of these on a column the contract does not declare ASCII changes its verdict from proved to unproved under every `semantics`; declaring the column ASCII in `requires` (the report prints the condition) restores it. Under `semantics="substrait"` the new option `non_ascii_text` allows `COMPUTE`, so the functions of the new group `str.ascii` (`reverse`, `ascii`, `levenshtein`, `ilike` and the regular expressions) need the condition there too. Substrait's own `reverse` test cases on non-ASCII text are now disagreements of the ledger (`upstream/substrait-cases.json`).

  Under `semantics="substrait"` the nine functions that can report the issue (`upper`, `lower`, `reverse`, `ascii`, `levenshtein`, `ilike` and the three regular-expression functions) are unproved on `non_ascii_text` with or without the ASCII condition declared: the transfer is static, as for `substring_range`.

- A column of a narrow integer type (`TINYINT`, `SMALLINT`, `INTEGER`) is known to lie in its type's range, as a `BIGINT` column already was (D46). `CAST(i AS BIGINT) * 4` over an `INTEGER`, or an `INTEGER` substring offset, no longer needs an inferred precondition on the column's range; the run's schema check (#1540) holds the data to the declared type.

- `CAST(i AS BIGINT) * 4` over an `INTEGER` column is now 64-bit arithmetic in the model and is proved with no bound. The parser read a cast to an integer type as the width of its operand and modelled the product as `WRAP32`.

- In Ibis, the calendar functions of a UTC timestamp (`date()`, `time()`, the casts to a date and a time, `year()` and the other extracts, `epoch_seconds()`, `truncate`, `bucket` and `strftime`) now run on its UTC wall clock, whatever the session's time zone (D69, #1725). Arithmetic with intervals, the difference of two instants and the cast to a string stay refused.

- The Spark engine's and the file scans' refusals end with what to do instead: run it with `engine='duckdb'`, split the query, declare the column's file type, or use a local file. The test that every refusal names a fix covers the engines.

- Refusals of the Ibis and SQL frontends end with what to write instead: a literal in place of a column where a constant is needed, a column to order by, or a rewrite with a supported operation. A test checks that every frontend refusal does.

- Refusals of the SQL writer end with what to do instead: a literal in place of a column where a constant is needed, or a rewrite of the step. A test checks that every writer refusal does.

- A Polars left join raises where its condition raises on a pair that passes the other comparisons, as the inner, semi and anti joins and DuckDB do (#1857). The left join read its matches twice, which made Polars cache them and fuse the filter into a nested-loop join below the raise check, so the check never saw a pair the comparison rejects. It now reads them once.

- A pipeline node refreshed on Spark keeps its view's state in Spark's store from its first state on (#1881). Before, the view was built on the DuckDB connection the stage reads its sources through, so its state was a DuckDB table and every merge moved the view's rows through DuckDB in the driver.

- Ibis: a substring whose length comes from a column is refused with a message that says to use a constant length or `ifelse`. The replay ledgers are rewritten: the multi-quantile, mode, `count_distinct_star`, arbitrary, ordered first/last and expression-window rows now agree or are unproved.

- A cast of an integer count of seconds, milliseconds or microseconds to a
  timestamp now raises (`overflow`) where it lands outside 0001 to 9999, the
  reference's timestamps (D32). Sverify reports it as an issue unless the
  count's bounds rule it out, and the written SQL and the Polars plan raise at
  run time. Before, such a cast was proved with no precondition (#1947).

- `log(x, base)` with a NULL argument is NULL at DuckDB, Spark and Polars, also where the other argument would raise (`log(NULL, 0)`, `log(NULL, 1)`), as the reference reads a call with both arguments present only (#1990). DuckDB's written SQL raised there, since its raise helper does not return NULL for a NULL guard column; the shared writer and the Polars lowering now guard the domain check against a NULL argument. `log(1.0, 0)` still raises.

- A plan whose timestamp, instant or time-of-day column has a precision other than microseconds (`precision_timestamp(9)`, `precision_time(3)`) is refused when it is read. The checker used to read a nanosecond count as microseconds, so a comparison of `precision_timestamp(9)` with `precision_timestamp(6)` compared raw counts of different units (#2004). Literals finer than microseconds are refused too. D61 is recorded in `docs/decisions.md`.

- - Fixed: a postcondition that reads a list column was proved under a lens that ignores the order of a list's elements (`elements="multiset"`, the plan bound) though a lens-equal result can falsify it (`list_position(pair, a) = 1`). The report now lists `elements` among what the condition depends on and the observation ignores (#2005).

- A typed decimal NULL literal in a Substrait plan reads with its declared decimal kind, so calls of only such NULLs (`negate`, `abs`, `add`, `coalesce`, `nullif` and the others) are read instead of refused as "a DECIMAL result of non-decimal arguments" (#2026).

- The facts that DuckDB 2.0.1 changes were probed again (#2045), and 2.0.1 is still not a probed version: runs on it keep their `EngineVersionWarning` until the rest of its test tree is replayed. A constant `WHEN` that raises no longer raises while planning (DD-7 is fixed upstream), `MIN % -1` returns 0 instead of raising, `fsum` and `favg` of an infinity give the infinity, and `list_contains([], NULL)` gives FALSE where 2.0.0 and the model give NULL. The DuckDB writer now guards the needle of `list_contains`, so a plan gives NULL at both versions, and the report lists the construct when SQL is read natively. `string_split('', '')` is `[]` at 2.0.1 and `['']` at 2.0.0, and Lean no longer evaluates that cell. The 2.0.0 facts stay for users still on it.

- Fixed: a CTE named like a table it reads (`WITH t AS (SELECT a FROM t) ...`) no longer crashes the SQL lift with a `RecursionError`. A CTE's body sees the tables and the CTEs defined before it, as in DuckDB.

- A run-time check that fires during `sverify refresh` (a product that overflows to infinity, a guard of the plan) now holds the node: exit 7 and the held alert, which names the check and says what to state in `requires=`. It was an error, the code for a crash. A direct `Report.run` still raises the engine's error, and `sverify check` says as before that the plan raises at run time. The run stopped part-way, so the node's in-memory state is dropped: at its next refresh a node with a sink resumes from the sink, and a node without one starts from scratch.

- A `BETWEEN` of a `BETWEEN` in a SQL query lifts to a plan whose size is linear in the nesting depth. Each level doubled the plan, so thirty levels never finished.

- A Delta sink no longer refuses its own constraint on the refresh after an insert-only change when the node's ensures is `isnull() | (>= 0)` on a column that is never NULL: Delta stores that constraint without its `IS NULL` part, and the sink now compares the two as the same condition.

- A fourth agent skill, `sverify-patterns`, writes common data engineering patterns with the contract each proves: deduplicating, sessionizing, reconciling and double entries, funnels, floating point aggregates, slowly changing dimensions, running balances and FIFO matching, counters and time-weighted averages, and gap filling. Each reference gives the rule in Ibis and SQL, and its code runs in the tests.

- The dbt replay covers the projects inside `dbt-tests-adapter` 1.20.0's pytest classes (175 distinct projects, 128 tests: 8 proved, none unsound), beside dbt-utils and dbt-expectations ([#859](https://github.com/AlexanderNenninger/substrait-lean/issues/859)). sverify-dbt refuses a model whose compiled SQL does not tokenize, where it crashed.

- The dbt replay ledgers are refreshed: dbt-utils now proves 3 tests (was 1) and dbt-expectations reads its row-level tests ([#859](https://github.com/AlexanderNenninger/substrait-lean/issues/859)). `replay/constructs.json` names the issue or design reason of each refusal.

- `python -m sverify_dbt.replay --check` also reports a ledger entry that waits on a closed issue ([#859](https://github.com/AlexanderNenninger/substrait-lean/issues/859)).

- sverify-dbt refuses a model that reads a table function such as `read_csv('…')`, naming it, before DuckDB plans the SQL: DuckDB opened the file or URL when it bound the function ([#891](https://github.com/AlexanderNenninger/substrait-lean/issues/891)). `range(…)` is still read.

- The repository variable `AWS_RUNNERS=off` skips CI's `aws-probe`, so every job runs on GitHub's runners.

- `UPPER` and `LOWER` map each Unicode scalar value as DuckDB, Polars and Spark all map it, and raise only on the scalars they map differently ([D51](decisions.md)): 157 for `UPPER`, 57 for `LOWER` (the 56 that differ and every `Σ`, whose mapping depends on its context). The raise is the new issue `Issue.caseDiffers` (`text the engines' case mapping treats differently`) under the new option `case_mapping` (`ERROR`, `COMPUTE`; Substrait's is `COMPUTE`), no longer `Issue.nonAscii` under `non_ascii_text`. `ILIKE`, `reverse`, `ascii`, `levenshtein` and the regular expressions keep D43.

  A plan with `UPPER` or `LOWER` on a column that is not declared ASCII is no longer unproved: the report suggests the precondition that the column is in the function's agreed alphabet, with none of the scalars it raises on (`upper_agreed`, `lower_agreed`; ASCII implies both); the checker's request names the declared text facts under the key `text`, a list per column, and `Report.check_inputs` checks it on the data on DuckDB, Polars and Spark, the supplementary-plane scalars included. `é`, `Ω` and the rest of the agreed alphabet pass. The reference's `Text.upper` and `Text.lower` are definitions over a generated table (`python -m sverify_dev.case_mapping`, `core/Sverify/Core/CaseTable.lean`), not black boxes.

  Spark's writer calls `collate(upper(collate(x, 'UNICODE')), 'UTF8_BINARY')`, which does not follow the JVM's default locale. Snowflake's writer refuses `UPPER` and `LOWER` of anything but a literal until its case mapping is recorded. The guards of DuckDB and Spark raise on the same scalars the issue reports.

- The case-mapping tables of DuckDB, Polars and Spark are recorded (`engines/<engine>/probes/case-tables.json`, `characterization/case-differences.json`, `sverify_dev.case_tables`): 213 Unicode scalar values differ between the engines (157 for `upper`, 56 for `lower`), all of them DuckDB's simple mapping against the full one Polars and Spark share, plus the final sigma as a context rule.

  Spark's case mapping is recorded by its source: ICU's `UCharacter` under the default `spark.sql.icu.caseMappings.enabled`, the JVM's `String` under `false`, both in the JVM's default locale. The tables agree across pyspark 4.0 to 4.3, the two paths and the default locale; under a Turkish, Azeri or Lithuanian JVM locale `lower` (and, in a string with a non-ASCII scalar, `i` and `I`) map otherwise (`engines/spark/probes/case-tables-settings.json`). Polars's source is cited, and `tests/test_case_tables.py` re-probes DuckDB and Polars at the installed version.

  Spark's writer form for `UPPER` and `LOWER` on text not proved ASCII is recorded as a fact (`spark-case-collated`): `collate(upper(collate(x, 'UNICODE')), 'UTF8_BINARY')` maps as the table under every JVM locale tried, on drivers and executors, on pyspark 4.0 to 4.3, and returns a byte-compared string. The plain functions follow the JVM's default locale, against their javadoc (upstream ledger entry SP-9).

- The dbt replay of the adapter suite no longer builds the projects that define no test, and the `dbt` CI job's timeout is 30 minutes.

- Delta sinks and sources work with newer `deltalake` releases, whose `DeltaTable.history` returns an iterator rather than a list.

- On the ARM Hetzner runners, pull request runs only restore caches; `arm-cache.yml` saves the ARM caches on main.

- CI can send its four longest jobs to a fixed Hetzner runner host (label `hetzner`) when the repository variable `HETZNER_RUNNERS` is `on`; off by default.

- The Hetzner runner hosts are x86 (two servers in Helsinki): `hetzner` jobs ask for X64, and `arm-cache.yml` is gone.

- Polars's reciprocal bound for a double division (`x / c`) is now stated only where the divisor is not subnormal, and for every divisor without a column reference, a constant expression included, not for literals alone. Below the smallest normal, `1 / c` overflows on Polars and the plan has no bound; a constant expression such as `7.0 * 7.0` gets the reciprocal's bound where it had the exact quotient's. `rule_div_le_recip` proves the reciprocal's bound is at least the exact one's, so a short frame, which Polars divides exactly, is covered too. Ruling 157.

## 0.8.0 (2026-11-09)

Engines become packages of their own (`sverify-duckdb`, `sverify-polars`, `sverify-spark`), DataFusion is gone, and the reference's floating-point and window semantics are proved further. Some public names moved; the entries below say where.

### DataFusion removed

Sverify no longer supports DataFusion: the `datafusion` extra, its runner and its profile are gone, and `engine='datafusion'` is refused. The entries below that mention DataFusion describe changes made before its removal.

### A sink no longer writes an older state over a newer record

When another process committed a later version of a node between this
refresh's read of its sources and its read of the sink, the refresh took the
higher source version on record for a table dropped and created again, and
wrote its older rows over the newer ones; the next refresh of the other
process put them back (#1025). A lower version of the same table (the same
table id) now means this refresh is behind: it skips, and the sink keeps the
later state. A source whose table id changed is still rewritten in full
(#516). Found by the test that pins `Sink._commit` to the Lean model's
`Refresh.next` (#933).

### Window sums of doubles have the plan's bound

- A window `SUM` or `AVG` of doubles has a bound again: `Report.epsilon`
  gives its column the bound of the input's row cap, as for a grouped one,
  proved under the same conditions
  ([#1032](https://github.com/AlexanderNenninger/substrait-lean/issues/1032)).
  It rests on each engine's window algorithm, a new option
  (`window_sum_algo`) with a fact per engine: DuckDB, Polars and Spark sum
  each frame's own values (a tree, each frame anew, or a running sum). A
  window `VARIANCE` or `STDDEV` still has no bound (#918).
- The options a plan depends on include its windows' sort keys and partition
  keys. A window over a key now takes its evidence from the engine's NULL
  placement row.

### Postconditions on doubles that hold on every engine run

- A postcondition that reads a double `SUM`, `AVG` or statistic, and holds of
  every value within the column's bound and of its sign, now runs on every
  engine, without `sv.approx`. Before, the whole plan was refused with
  "write it as sv.approx(...)", even for `_.total >= 0`
  ([#1045](https://github.com/AlexanderNenninger/substrait-lean/issues/1045)).
  A postcondition that only the reference's exact value meets is still
  refused, naming `sv.approx` as the way out.

### Engine and writer refusals name their exit

- Every refusal of the Polars translator, the DataFusion runner and the
  Spark and Snowflake SQL writers now ends with what to do next:
  `run it with engine='duckdb'` and the issue that tracks the engine, or a
  rewrite where one keeps the result (a cast to fewer digits for Spark's
  decimals). Before, "Spark window functions need an ORDER BY", "Snowflake's
  LN is not documented to be C's libm" or "DECIMAL(40, 2) is not a decimal
  type Polars has" named none
  ([#1047](https://github.com/AlexanderNenninger/substrait-lean/issues/1047)).
- A writer hook a dialect lacks reads "the spark writer does not write
  integer division yet: run it with engine='duckdb' (see #271, …)", in place
  of "spark: integer division is not implemented".

### SQL and Ibis refusals name their exit; Lean's refusals are `UnsupportedError`

- A plan the checker refuses now raises `UnsupportedError` (still a
  `ValueError`), "substrait-check --contract refuses the plan: …", ending with
  the open coverage issues. Before, the Ibis path raised a plain
  `ValueError`, which `except sverify.errors.SverifyError` missed, and
  `sv.sql`, `Report.to_substrait` and DataFusion worded the same refusal three
  other ways ([#1050](https://github.com/AlexanderNenninger/substrait-lean/issues/1050)).
- The SQL lift names a rewrite or an issue for DISTINCT ON, QUALIFY, named
  windows, LATERAL, PIVOT, SAMPLE, JOIN USING, correlated subqueries,
  WITH RECURSIVE, an aggregate of a DATE at midnight and the SQLGlot
  disagreements SG-4, SG-8 and SG-9; the Ibis producer names #60 or #327 for
  an operation it does not map yet
  ([#1049](https://github.com/AlexanderNenninger/substrait-lean/issues/1049)).
- Unsigned integers and zoned or non-microsecond timestamps name a cast and
  their issues (#350, #323).

### The unsigned and zoned-timestamp refusals say where the cast goes

- "unsigned integers (uint32) are not supported yet (#350)" and the
  timestamp refusals now say to cast the column before sverify reads the
  table: an Ibis cast after the read does not help, since the read itself
  carries the type
  ([#1050](https://github.com/AlexanderNenninger/substrait-lean/issues/1050)).

### Refresh, export, sharding and sverify-dbt refusals name their exit

- `NotIncrementalError` from a standalone view names the way out: a view in
  a `Pipeline` (a node built with `.pipe`) is recomputed and diffed instead.
  `AuditError` says what to check and where to report a mismatch; a
  precondition on a view says to state it in the `ensures` of the transform
  that builds it; foreign keys in views name #869
  ([#1051](https://github.com/AlexanderNenninger/substrait-lean/issues/1051)).
- `ExportError` for a relation, expression or function `to_substrait` cannot
  write names `report.to_sql(dialect)`
  ([#1053](https://github.com/AlexanderNenninger/substrait-lean/issues/1053)).
- `NotShardable` for a `SUM` or `AVG` of doubles names
  `run_sharded(reproducible=sv.equivalent(floats="plan"))` in place of the
  deprecated `float_order="any"`
  ([#1054](https://github.com/AlexanderNenninger/substrait-lean/issues/1054)).
- sverify-dbt says that dbt still runs a test it does not map, a foreign key
  of a result or a Python model's tests, how to map it
  (`dbt_utils.expression_is_true`, `{{ ref() }}`), and keeps sverify's own
  exit in a refusal; before, it kept only the message's first line
  ([#1055](https://github.com/AlexanderNenninger/substrait-lean/issues/1055)).
- `sv.asof_join`'s docstring no longer claims operators Lean verifies: the
  join has no theorem of its own and is proved as any plan, by
  `contract_sound_all` and `Rel.keys_sound_all`, which `docs/proofs.md` now
  lists for it ([#1052](https://github.com/AlexanderNenninger/substrait-lean/issues/1052)).

### A sixth tour notebook: running it in production

- [`notebooks/06_running_in_production.py`](notebooks/06_running_in_production.py)
  covers the work around a proved pipeline: `sverify check --diff` and
  `--fix` on a pipeline's file, a test with `sverify.testing.assert_contract`,
  a credential by name (`Secret`), OpenLineage events whose contract the
  next team proves again, and an hourly rollup whose state
  `sv.arrives_within` bounds, with a late batch refused before it lands
  ([#1056](https://github.com/AlexanderNenninger/substrait-lean/issues/1056)).

### The checker decides what a postcondition ignores

- What an observation (`sv.equivalent`) ignores of a postcondition, and which
  open choices of the plan it reads, now come from the checker
  ([#1071](https://github.com/AlexanderNenninger/substrait-lean/issues/1071)).
  That a postcondition does not depend on the sign of a zero is a theorem
  (`Expr.robust_of_depends_canon`) where it was an assumption.
- A postcondition proved on every order of the reference, but not on every
  result it allows, reads an open measure (`VAR_*`, `STDDEV_*`, `COVAR_*`,
  `CORR`, `QUANTILE_CONT`, a double `SUM` or `AVG` added in another order).
  Under an observation other than the plan's bound, its route's evidence is
  now `tested`, not `proved`. Nothing that ran is refused.

### The checker stays within its memory

- `repeat(s, n)`, and Ibis's `rpad` and `lpad` built on it, are evaluated
  into one string. A count such as `10⁹` built a list of `n` pieces first and
  took the checker past 23 GB, which hung a 16 GB laptop; the same request now
  peaks at 3 to 6 GB, a few copies of its 1 to 2 GB result
  ([#1074](https://github.com/AlexanderNenninger/substrait-lean/issues/1074)).
- A checker request that takes `substrait-check` past 4 GB stops the checker
  and raises `CheckerMemoryError` (a `MemoryError`), and the next request
  starts a new checker. `SVERIFY_CHECKER_MEMORY_MB` sets the cap; 0 turns it
  off. The cap applies on Linux and macOS.

### `verify` checks contracts at their earlier speed again

Since the checker's contract check was split into parsing and checking
(#1088), it built every table's knowledge, its schema parse included, again
at each read of each analysis pass, and a contract check took about twice as
long: TPC-DS q27 743 ms where it took 145 ms. It builds that knowledge once per
request again, and gives the same answers.

### One report per checker answer

- `sv.verify` and `sv.from_substrait` build their reports in one place from
  the checker's answer, so a re-checked import now carries everything a
  verified plan does
  ([#1088](https://github.com/AlexanderNenninger/substrait-lean/issues/1088)):
  - its assumed issues (a `SUM` that may leave its type, an overflow to `±∞`)
    are listed in `report.assumed` and checked on the data while the job runs,
    where the import used to drop them;
  - the checks the checker discharged (`unchecked`), the optimized plan, the
    per-relation row bounds, `rows_exact` and the margin checks of threshold
    filters (#929).

### One delta query per batch

- An incrementally maintained view runs its delta plan as one query per
  batch on every engine. The checker used to split it into union-free terms,
  one query each, for DataFusion's Substrait consumer: a 2-table join ran 3
  queries a batch and a 3-table join 7. Batches of the 3-table join now take
  about half the time on DuckDB and Polars.
  `sverify.engines.delta_plans` returns a one-item list.

### Leaner plans and copy-free tables

- Written plans no longer wrap each double operation in `nanvl(x + 0.0, NaN)`
  for DataFusion. Plans of double arithmetic are about a fifth smaller, and
  Polars runs them up to 5 times faster.
  `Report.to_substrait` still gives other Substrait consumers canonical
  doubles (ST-4).
- `Connection.put` stores a table as given, without copying it.

### The checker classifies issues and evidence

- `substrait-check --contract` says per issue whether it is assumed and
  checked on the data while the job runs (`"assumed"`: a `SUM` that leaves
  its type, an overflow to `±∞`), and its exit code no longer counts those as
  unproved: a plan whose only issue is an assumed `SUM` overflow exits 0, as
  sverify's report already said
  ([#1088](https://github.com/AlexanderNenninger/substrait-lean/issues/1088)).
- An overflow to `±∞` is reported only under the reference: under another
  profile the request names (`semantics="duckdb"` included, which sverify now
  sends), the engine gives `±∞`.
- The report's `engines` block gives every engine a route may reach a
  verdict, DataFusion included (`"profile": false`), and says per engine why a
  translated run rests on tests (`"tested_because"`) and what evidence it
  carries (`"translated_evidence"`)
  ([#1166](https://github.com/AlexanderNenninger/substrait-lean/issues/1166)).

### Verified plans run on Polars without the checks the proof discharged

- `Report.run` on Polars leaves out the per-row run-time checks of a
  guard-free plan once it has checked the preconditions on the batch
  (`guard_free`, `Rel.polars_sound`). The checks of assumed `SUM`s and of
  `±∞` stay. On the catalogue's 52 proved plans, Polars's plans hold 107 guard
  columns where they held 206
  ([#1166](https://github.com/AlexanderNenninger/substrait-lean/issues/1166)).
  With `check_requires=False`, and on engines whose writer no theorem covers
  without its guards (DuckDB, Spark, Snowflake), every check stays.

### Every tested engine row names the issue tracking its proof

An engine profile's observation rows that rest on tests or probes, not on a
Lean theorem, now name the issue that tracks their proof, and the checker
refuses a profile with a row that names none (`EngineProfile.tracked`,
#1131, #1166). `--options` and `--realizability` print each row's `issue`
and the engine `version` its facts were checked at, beside its `facts` and
`theorem`. DuckDB's `MIN % -1` row, which the generated lowering entry
covers, is marked proved (`Lowering.duckdb_exact`).

### Routes name their evidence

- A route keeps the provenance the checker gives for its class: `route.theorems`
  for a proof, `route.facts`, `route.version` (the engine version the facts
  were probed at) and `route.issues` (the issues that track them) for a test. Its line names them:
  `shim (integer division rewritten to truncate); evidence proved by Rel.polars_sound, Polars.int_div_trunc`.
  The report's JSON carries the four fields
  ([#1166](https://github.com/AlexanderNenninger/substrait-lean/issues/1166)).
- `print(report)` shows an `evidence:` line per engine before any run, so a
  plan that rests on tested facts on an engine says so before it runs there.
- Evidence is `proved` only where every choice the class rests on is proved in
  Lean; a probe, a row without evidence or an option without a row counts as
  `tested` (the catalogue's `control-max-exact` on Polars is now tested). Before, a plan
  whose rows were all probes read as proved.
- The engine versions come from the checker's profiles alone; the copy in
  `sverify.routes.PROFILES` is gone.

### Routes take the checker's verdict

- The class, evidence, shims and refusals of a route come from the checker's
  verdict per engine (`substrait-check --contract`'s `"engines"`), and the
  transfer route takes the checker's transfer check (`Rel.transfer_of_transferB`)
  over every option the plan reads
  ([#1166](https://github.com/AlexanderNenninger/substrait-lean/issues/1166)).
  A sort whose NULL placement the plan states now transfers to an engine that
  gives it as stated (17 catalogue plans verified under Polars's or Spark's
  semantics now reach DuckDB); an integer `SUM` verified under Spark's
  semantics no longer transfers to DuckDB, whose `avg_int_result` differs in
  the group the check reads.
- A proof of the engine's model names the facts that say the engine is that
  model: `evidence proved by Rel.polars_sound on polars's model (facts …)`.
- A report read back with `Report.from_json` keeps the checker's verdict, and
  routes as it did.

### Shims the engines share are proved once, as `Shim.*`

The lemmas for shims that several engines' translations write the same way
moved from `Polars.*` (and Spark's copies of them) to `Shim.*` in
`engines/Sverify/Engines/Shims.lean`: `one_zero` (`-0.0` as `0.0`), `null_order`,
`sum_empty_null`, `avg_trunc` (an integer `AVG` as the truncated mean) and
`makes_infinite` (#1166). DuckDB's, Polars's and Spark's rows cite them,
so `--options` and the realizability table name `Shim.one_zero` where they
named `Polars.one_zero` or `Spark.one_zero`.

### The analysis, a Lean package of its own

What `verify` proves of a plan under the core, the contract analysis, keys,
issues, sharding and guard elimination, moves into `analysis/`, the Lake
package `sverify-analysis` with modules `Sverify.Analysis.*`
([#1189](https://github.com/AlexanderNenninger/substrait-lean/issues/1189)).
It builds on the core alone, with no engine in it, and CI checks that it
does. No theorem changed.

### Black boxes come from the engine package's catalogue

The reference's semantics no longer hold DuckDB's black boxes. A black box is a
row of a black-box catalogue (`Boxes`) that an engine package supplies, and the
core, `Rel.Allowed` and their theorems are parametric in it
([#1189](https://github.com/AlexanderNenninger/substrait-lean/issues/1189)).
DuckDB's rows, their evaluators and the opaque functions behind them are in
`SubstraitLean/DuckDBBoxes.lean`, and the core holds no `opaque` black box.
A package that builds its own checker opens DuckDB's catalogue with
`open scoped Substrait.DuckDB` before calling `checkerMain`
(`SubstraitCheckExamples/DummyEngine.lean`). Verdicts do not change.

### The default engine is the plugin's

- Where no engine is named (`sv.connect()`, `Node.refresh()`, `sverify refresh`),
  plans run on the installed engine whose plugin is the default
  (`ProfilePlugin.default`: DuckDB), or else the first local one. With no engine
  installed, running a plan is an error that names what to install; `verify`
  needs no engine ([#1189](https://github.com/AlexanderNenninger/substrait-lean/issues/1189),
  [#1288](https://github.com/AlexanderNenninger/substrait-lean/issues/1288)).
- An engine whose integer `//` and `%` floor says so in its plugin
  (`ProfilePlugin.floor_division`, Polars's); the Ibis producer and the division
  hints read it, where they named Polars before.

### An engine's name in prose

`ProfilePlugin` gains an optional `title`, the engine's name as prose and
the generated tables write it (`DuckDB`). The contract census, the coverage
table and the realizability page take their engines and names from the
installed plugins ([#1189](https://github.com/AlexanderNenninger/substrait-lean/issues/1189)),
so Spark's rows in `docs/realizability.md` now read "Spark".

### Every engine is a plugin

Sverify finds its engines in the entry-point group `sverify.profiles` and
nowhere else, its own among them: DuckDB, Polars, Spark, DataFusion and
Snowflake's dialect register a `ProfilePlugin` there, as a package from
outside does ([#1189](https://github.com/AlexanderNenninger/substrait-lean/issues/1189)).
`ProfilePlugin` gains optional fields for a runner (`runner`, `local`,
`optional`, `session`, `modules`, `read_settings`) and a SQL dialect
(`dialect`), so an engine from outside gets `connect`, `run` and `to_sql` as
the built-in ones have them. Entries for one engine merge field by field
([Engine profiles from outside](engine-profiles.md#engine-profiles-from-outside)).
After upgrading an editable install, run `uv sync` so its metadata carries
the entry points.

### Engines-common, a Lean package of its own

What every engine shares moves into `engines/`, the Lake package
`sverify-engines` with modules `Sverify.Engines.*`: the Engine structure,
the table machinery (`EngineProfile`, the observation rows' constructors,
the option-wise transfer), the shared shims `Shim.*` and the
`check_generated` switch ([#1189](https://github.com/AlexanderNenninger/substrait-lean/issues/1189)).
It builds on the core alone, and CI checks that it does. No theorem
changed.

### Engines' function support and shims come from their plugins

- Which functions an engine runs, those it refuses with a reason of their own,
  the guards its dialect writes and what its shims do are the engine's plugin's
  (`ProfilePlugin.functions`, `window_functions`, `refuses`, `guards`,
  `shim_text`), no longer tables in sverify
  ([#1189](https://github.com/AlexanderNenninger/substrait-lean/issues/1189)).
- `sverify.engines.to_sql` takes a dialect by name: `to_sql(plan, "snowflake")`.
- Breaking: `sverify.engines.DUCKDB` and `SNOWFLAKE` are removed; name the
  dialect (`"duckdb"`, `"snowflake"`), or get its object with
  `sverify.sql.dialect_of`.

### sverify-polars installs without Polars

`sverify-polars` is the light layer of the Polars engine, as `sverify-spark`
is Spark's ([#1189](https://github.com/AlexanderNenninger/substrait-lean/issues/1189)):
its plugin and facts, enough to verify under `semantics="polars"`. Polars and
NumPy are its extra `run`, which `pip install sverify[polars]` installs as
before. A run without Polars says to install `sverify[polars]`.

### Profiles come from the installed plugins

- `verify(semantics=...)` takes the reference, DuckDB's semantics and every
  installed engine profile, as the plugins declare them:
  `sverify.profiles.ProfilePlugin.profile`, which defaults to whether the
  plugin brings a checker of its own, so a profile package from outside
  sverify keeps working unchanged. Substrait's own profile is a built-in
  plugin (`substrait`). `sverify.contracts.semantics_names()` lists what is
  installed ([#1189](https://github.com/AlexanderNenninger/substrait-lean/issues/1189)).
- `sverify.report.Semantics` and `sverify.engine.Engine` are now `str`, no
  longer `Literal` types that listed the built-in names.

### DuckDB is a package of its own: sverify-duckdb

sverify's DuckDB engine moves into the distribution `sverify-duckdb`
(`engines/duckdb/`, package `sverify_duckdb`), released with sverify at its
version ([#1189](https://github.com/AlexanderNenninger/substrait-lean/issues/1189)).
`pip install sverify` installs it with DuckDB, as before, and it registers its
`ProfilePlugin` in the entry-point group `sverify.profiles` as a package from
outside does. DuckDB's facts move to `engines/duckdb/facts/`, the replay of
its sqllogictests, the fuzz findings and the probes to `engines/duckdb/replay/`.

The DuckDB dialect module `sverify.sql.duckdb` is now `sverify_duckdb.dialect`
(`DUCKDB`); `"duckdb"` still names the default dialect.

For now `sverify` itself depends on `sverify-duckdb[run]` and on DuckDB: the
table store behind `sv.connect()` runs on DuckDB (`sverify_duckdb.DuckDBStore`). An engine-free base, with
every engine an extra (#1288), waits on a table store that does not need it.

### Polars is a package of its own: sverify-polars

sverify's Polars engine moves into the distribution `sverify-polars`
(`engines/polars/`, package `sverify_polars`), released with sverify at its
version ([#1189](https://github.com/AlexanderNenninger/substrait-lean/issues/1189)).
`pip install sverify[polars]` installs it, and with it Polars and NumPy, as
before. It registers its `ProfilePlugin` in the entry-point group
`sverify.profiles` as a package from outside does. Polars's facts and probes
move with it, to `engines/polars/facts/` and `engines/polars/probes/`.

`sverify.polars_engine` is now `sverify_polars.engine`, and
`sverify._polars_shims` is `sverify_polars.shims`.

`ProfilePlugin` gains three optional fields, so an engine package provides
what sverify asked of Polars by name before: `run_tables` (a run over Arrow
tables, which `sverify.engines.run_sharded` uses), `guard_free_theorem` (the
theorem behind a run without the checks a contract report discharged) and
`fallbacks` (the nodes a plan runs outside the engine's chosen executor,
which `streaming="require"` refuses).

### Spark is a package of its own: sverify-spark

sverify's Spark engine moves into the distribution `sverify-spark`
(`engines/spark/`, package `sverify_spark`), released with sverify at its
version ([#1189](https://github.com/AlexanderNenninger/substrait-lean/issues/1189)).
`pip install sverify[spark]` installs it with PySpark. It registers its
`ProfilePlugin` in the entry-point group `sverify.profiles` as a package from
outside does. Spark's facts, probes and fuzz findings move with it, to
`engines/spark/facts/` and `engines/spark/probes/`.

The Spark SQL dialect moves with the engine: `sverify.engines.SPARK` and
`sverify.engines.SPARK_CONF` are now `sverify_spark.dialect.SPARK` and
`sverify_spark.dialect.SPARK_CONF`, and `to_sql(plan, "spark")` needs
`sverify-spark` installed. `sverify.engines.run_spark`, deprecated since 0.5,
is gone: write `sverify.engines.run(con, plan, "spark")`, or pass your own
Spark session in place of `"spark"`.

### Calendar functions from 0001 to 9999 (D32)

- `date_part`, `date_trunc` to a week, month, quarter or year, `date_bin`,
  `strftime` and adding months work on every timestamp from 0001-01-01 to
  9999-12-31 on DuckDB, Polars and Spark. Truncations used to raise outside
  1677 to 2262, DataFusion's nanosecond range.
- A DATE or TIMESTAMP value lies in 0001 to 9999 by its type. Reading a
  table whose DATE or TIMESTAMP column holds a value outside it fails,
  naming the column, how many values and one of them. A computed date or
  timestamp outside it raises "outside the reference's timestamps" in a
  calendar function; a column read needs no guard or precondition.
- A `date_bin` origin outside 0001 to 9999 is refused when the plan is
  checked.

### A bound on `abs(x)` bounds `x`, and a `SUM` no longer depends on `avg_int_result`

A precondition `_.x.abs() < c` or `_.x.abs() <= c` on a double now bounds
`x` between `-c` and `c`, as `_.x.between(-c, c)` does, so a window or grouped
`SUM` or `AVG` of it raises no possible domain error. A call now reads only
the options of its group that apply to it (D34): a `SUM` no longer depends on
`avg_int_result`, which kept plans such as `h2o-groupby-q1` and `ssb-q1.1`
from transferring between profiles
([#1200](https://github.com/AlexanderNenninger/substrait-lean/pull/1200)).

### Window functions on Polars run natively

- Ranks, `NTILE`, `PERCENT_RANK`, `CUME_DIST`, frame aggregates and
  `FIRST_VALUE`, `LAST_VALUE`, `NTH_VALUE` run as Polars expressions on the
  streaming engine, with no Python in the window path. A running `SUM` over
  10⁵ rows takes 16 ms instead of 93 s
  ([#1269](https://github.com/AlexanderNenninger/substrait-lean/pull/1269)).
- A double `SUM` or `AVG` over a frame adds the frame's own values: a running
  sum for frames from the partition's first row, blocks of rows otherwise.
  The Polars profile's `window_sum_algo` is `RUNNING_ADD` and `TREE`, within
  the plan's bound as before (polars-window-agg). Polars's own
  `rolling_sum`, a sliding sum whose result is no sum of the frame, is not
  used.
- A `RANGE` frame with offsets over a date or timestamp key runs per
  partition; without `PARTITION BY`, its bounds take one in-memory step
  (`search_sorted`).

### `-0.0` as the engines compute it

- The reference computes doubles as IEEE 754 does, `-0.0` included:
  `0.0 * -1.0` is `-0.0`, and an `AVG` that underflows may be `-0.0`.
  Comparisons, `ORDER BY`, `DISTINCT`, `GROUP BY`, join keys and window
  partitions read `-0.0` as `0.0` and every NaN as the NaN, as DuckDB, Spark
  and Polars do ([core semantics](../docs/core-semantics.md)).
- A `DISTINCT` row, a `GROUP BY` key and a `MIN` or `MAX` may be any member
  of its class in the input, or the class's canonical value: a group of
  `-0.0`s may come out as `0.0`, as Spark and DuckDB give it. Plans whose
  keys and arguments hold no doubles keep one result.
- `x / -0.0` and `x % -0.0` raise as `x / 0.0` does. DuckDB's profile gives
  IEEE's signed `±∞` for them, and its `atan2` of signed zeros C's value.
- Substrait's `divide` with `on_division_by_zero: IEEE` on doubles is IEEE
  division: `1.0 / -0.0` is `-∞`. `0.0 / 0.0` and `∞ / ∞` raise in the
  reference, as every operation that would create a NaN does; DuckDB and
  Polars give NaN. The DuckDB SQL lift writes `/` of doubles this way under
  `semantics="duckdb"`, and Polars runs it natively.
- Which zero `round` and `ceil` give a negative value that rounds to zero is
  left open (`round_zero_sign`): DuckDB and Polars give `-0.0`, Spark `+0.0`,
  and the reference `0.0`. Results are compared up to the sign of a zero
  there.
- Incremental `GROUP BY`, `DISTINCT`, `MIN` and `MAX` keep one state row per
  class of keys, with its canonical key; Lean proves the maintained view is
  one the reference allows.
- `decode_double` gives `-0.0` for its code. Parquet statistics bound
  canonical values, so a file whose minimum is `0.0` still prunes correctly
  when it holds `-0.0`.

### Spark's profile is Spark's own

- Spark's profile states what Spark 4.3.0 computes under ANSI mode, from its
  [facts](../engines/spark/facts/): NaN where an operation creates one, NULL
  for a logarithm of `x ≤ 0`, no IEEE division, and the shift counts modulo
  64. It was the reference's
  ([#271](https://github.com/AlexanderNenninger/substrait-lean/issues/271)).
- Until the checker reports under it
  ([#1288](https://github.com/AlexanderNenninger/substrait-lean/issues/1288)),
  `verify(semantics="spark")` gives the reference's report, with doubles that
  overflow allowed to be ±inf as before. `report.semantics` is `"reference"`,
  a `ProfilePendingWarning` says so, and the plan reaches Spark through its
  translation (route `translated`, before `native`).

### A plan that states `division_type: FLOOR` runs on every SQL engine

The SQL writer computes integer `//` and `%` with `division_type: FLOOR`
(the plans `semantics="polars"` writes) from truncating operations, as the
checker reads them (`Expr.floorDivOf`, `Expr.floorModOf`). DuckDB, Spark and
Snowflake no longer refuse such a plan before it runs: Spark's route proves
it again under `semantics="spark"` and runs it, and the written plan runs on
DuckDB with Polars's values. The route to DuckDB stays refused by the
transfer check, since the proof under Polars's profile does not carry over
to DuckDB's ([#444](https://github.com/AlexanderNenninger/substrait-lean/issues/444)).

### Polars's variances keep a NaN

On Polars, a `VAR_*` or `STDDEV_*` of a group with a NaN returns NaN, as the
reference does. Polars's streaming `group_by` over a one-row frame gives 0
for a NaN (polars-var-pop-one-nan); sverify's plans did not take that path,
and now return NaN whichever path Polars takes (`_polars_shims.nan_through`).
The variance is aggregated once and clamped when it is read, so a plan
computes `var` or `std` once per measure, where it computed it nine times.

### Spark's variances lose DuckDB's NaN guard

The NaN guard on `VAR_*` and `STDDEV_*` (DD-3) is a dialect hook,
`Dialect.var_nan`, on by default. A dialect leaves it out where its engine's
profile states the `agg.var` `stat_algo` row without the shim: Spark's, whose
own variance of one NaN is NaN (spark-var-pop-one-nan). Spark's written SQL
drops one `COUNT` aggregate per variance and each copy of it, 30 % of the SQL
of a grouped variance. DuckDB and Snowflake keep the guard.

### Snowflake SQL, checked against a live Snowflake

Sverify's Snowflake SQL was run on Snowflake 10.40.102 (#63), and the writer
changes where it did not give the reference:

- A string's raise (`UPPER` or `LOWER` of non-ASCII text, `repeat` past
  2^31 bytes) returned its message as the value, since a cast to `VARCHAR`
  never fails. It now raises.
- `SUBSTR` reads positions and lengths as 32-bit integers: a start of
  2^32 - 1 picked the last character. Starts and lengths are clamped below
  2^31, and a start from 2^32 on raises as on the other engines.
- `VAR_*` and `STDDEV_*` of doubles are refused: Snowflake's give 0 for
  `1e9 + {4, 7, 13, 16}`, whose variance is 30.
- A modulus of doubles is refused: Snowflake's `MOD` computes
  `a - b * TRUNC(a / b)` in doubles, so `MOD(1e308, 9.13e10)` is 0 where the
  remainder is 3.8e10.
- Semi, anti and outer joins failed to compile (`002031 Unsupported subquery
  type`): a correlated `EXISTS` now has its condition bare in the `WHERE`.
- `strpos` is Snowflake's own `POSITION`, which gives 1 for an empty needle
  and NULL for NULLs, and integer arithmetic of literals folds when the SQL is
  written. The strings fixture's Snowflake SQL drops from 57 kB to 26 kB.

### Decimals on Spark

Decimal plans run on Spark (#27,
[#739](https://github.com/AlexanderNenninger/substrait-lean/issues/739)):
`+`, `-`, `×`, comparisons, casts, `SUM`, `MIN` and `MAX`, at the reference's
types and rounding.

- Spark's `-x` and `abs` round a decimal past 34 significant digits
  ([SP-1](upstream/bugs/SP-1.json)). The writer negates as `0 - x` there,
  exact up to 37 digits, or 38 at a scale of 6 or less, and refuses a
  `DECIMAL(38, s)` with `s > 6`; `Spark.decimal_negate_sub` proves the choice.
- A sum or product whose type would pass 38 digits at a scale above 6 is
  refused, since Spark would cut its scale. A double cast to a decimal past
  18 digits and an `AVG` of decimals are refused too, each naming the
  construct.
- `sverify.testing.decimal_literal` keeps every digit of a decimal wider
  than 28 digits; it used to round them.
- A routed run on Spark sends a table to the session once: a later run over
  the same table keeps its view.

### Spark as a profile

`verify(semantics="spark")` checks an Ibis transformation under Spark's
profile, and its plan runs on Spark by the route `native`, in `Report.run`
and in `Node.refresh(engine="spark")`
([#739](https://github.com/AlexanderNenninger/substrait-lean/issues/739)).

- Spark 4.3.0's choices, from its facts, are a table of the checker
  (`substrait-check --options`), so a plan verified under the reference
  reaches Spark with its class and the shims it needs named, and one verified
  under Spark's profile transfers to DuckDB where the choices allow it.
- The shims are proved in Lean (`SubstraitLean/SparkShims.lean`), with
  `Rel.spark_sound`: a verified plan, as `sverify_spark.dialect` writes it, gives
  the reference's rows on Spark under ANSI mode.
- A run reads the Spark session's settings and refuses one that changes
  what the profile relies on (ANSI mode, the timestamp type, the session
  time zone, …), naming the setting and how to restore it; another Spark
  version warns, another major version is refused.
- `MIN` and `MAX` of doubles run on Spark.
- Tables go to Spark as Arrow: a table of a million rows registers in a
  twentieth of the time, and no Python worker starts.

### A recomputed aggregate names its own reason

A node whose aggregate has no delta rules, such as an AVG of integers, said
it was recomputed because it was "not incrementally maintainable (left join,
fetch or window)", operators the plan need not contain. Its status now names
the measure: "mean is a AVG of int64: only integer SUMs and DECIMAL and
DOUBLE SUMs and AVGs are kept" (#742, #248). Views that are not aggregates
keep the checker's reason.

### The SQL lift refuses string casts DuckDB rejects

- `'_12.12'::DECIMAL(4,2)` and `'1e-9999999999'::DECIMAL` are refused by the
  SQL lift. DuckDB raises on them, and the lift used to fold them to `12.12`
  and `0.000` (#747).

### A windowed population variance of a lone NaN is NaN

`VAR_POP` and `STDDEV_POP` over a window frame whose only non-NULL value is
NaN gave `0.0` through the written SQL, where the reference (`varOf`) gives
NaN. DuckDB's population variance of one value is 0 whatever the value
([DD-3](upstream/bugs/DD-3.json), `duckdb-var-pop-one-value`). The SQL
writer already returned NaN for a group with a NaN; the window form now does
too ([#758](https://github.com/AlexanderNenninger/substrait-lean/issues/758)).

### Credentials by name, and the credentials each node uses

Pipelines name their credentials and hold no value (#774). A
`sverify.io.Secret` says where a secret lives: `env:NAME`, `file:/path`,
`bao:kv/path#field` (OpenBao, and `vault:` for Vault, with token or GitHub
Actions OIDC login), `aws-sm:`, `gcp-sm:`, `azure-kv:` and `keychain:`
(extras `secrets-aws`, `secrets-gcp`, `secrets-azure`, `secrets-keychain`),
or a bare name that `[tool.sverify.secrets]` in `pyproject.toml` (or the file
`SVERIFY_SECRETS` names) maps. `Storage(credentials=...)`, `Secret` option
values, `FlightSource(secret=...)`, `Lineage(api_key=Secret(...))` and
`credentials=` on `from_query`, `from_frame`, `from_files` and `sink_from`
take them; `SecretError` names the secret, never its value (#775).
`FlightSource(token=)` is deprecated.

`node.credentials()`, each refresh entry (`StageRefresh.credentials`, and
`"credentials"` in the refresh JSON) and `sverify check` list the
credentials each node uses, by name, for reading or writing. `Storage(reads=,
writes=)` or the configuration declare a credential's scope, and `sverify
check` warns about a table outside it (`[scope]`) and about options given as
values (`[inline_credentials]`) (#778). A test plants sentinel secrets in
every source and sink type and greps every output for them (#777).

A Delta source's refresh reads the table's log twice where it read it four
times: the table `latest()` opened serves the change and the file listing
of that version (on S3, 383 requests per refresh became 309 in the
benchmark of the PR).

### The pipeline template keeps stored keys to the store that needs them

The template's `lake.yml` passes a stored key to a job only when the store
has no OIDC federation (R2), and the Tailscale client's secret only for
MinIO; S3, GCS and Azure log in through OIDC with nothing stored (#776).
`docs/for-enterprise.md` gives each environment's role read grants on the
sources and write grants on its stage only (#778), and says how a source
token reaches a pipeline by name.

### OpenLineage

A refresh emits OpenLineage run events with `lineage=` (`sverify refresh
--lineage` on the command line), to a JSON lines file, the console, an
HTTP endpoint such as Marquez or DataHub, or any transport the OpenLineage
client's configuration names
([#792](https://github.com/AlexanderNenninger/substrait-lean/issues/792)).
Each node is a job and each refresh a run, with its inputs and outputs at
their versions, `schema`, `columnLineage` from the plan,
`dataQualityAssertions` for the conditions checked on data, and a
versioned `sverify_contract` facet with the contract, each
postcondition's status, the route, quarantined rows and the verified plan.
`sverify.openlineage.read` and `marquez` read upstream events: a
`sverify_contract` facet that sverify proves again becomes a downstream
transform's `requires`, and other tools' assertions are checked evidence.
Off by default. The new extra `sverify[openlineage]` installs the
OpenLineage client for its configuration.

### `sverify check --format junit` is removed

0.7.0's `junit` output is gone before 1.x freezes the command: JUnit XML has
no schema, only the conventions of each CI system that reads it. Use
`--format sarif` for code scanning, `--format github` for annotations on a
pull request, or `--format json` (`schemas/cli.schema.json`) for anything
else.

### Breaking changes: the formats' names for 1.0

The three formats take the names 1.x keeps, from the API review's section K
(`api-review/PROPOSAL.md`). Each is now format 2,
and a reader maps what 0.x wrote
([docs/stability.md](stability.md#the-formats)).

- The sink's contract record names the node `node` (`Contract.node`, for
  `Contract.view`). Delta keeps it under the commit key `sverify.contract`,
  as Iceberg does in its table properties. A Delta table written before
  keeps its records under `sverify`, which `DeltaSource.contract()` and a
  resuming `DeltaSink` still read.
- The Substrait manifest says `semantics`, `equivalence` and
  `equivalence_components` for `profile`, `observation` and
  `observation_components`, and `rows` is an integer. `sv.from_substrait`
  reads exports of format 1.
- The report's JSON says `semantics` in each route and `equivalence` in the
  report and each route. Postconditions, issues and assumptions take the
  shape of a SARIF 2.1.0 result
  ([#793](https://github.com/AlexanderNenninger/substrait-lean/issues/793)):
  `ruleId` (the code in snake_case: `may_be_false`, `division_by_zero`,
  `sum_overflow`), `level` (`error`, `warning`, `note` or `none`, for
  `error: bool`), `kind` (`pass` or `fail`), `message.text`, and sverify's
  fields under `properties`. One `ties` object holds the places and the keys
  that would close them, for `tie_places` and `ties`. Suggested
  preconditions are lists of `needed` objects, under `needs`, for
  `suggested`. The top-level `hints` and an issue's `expr` are gone: each
  issue keeps its `hint` and `shown`. `Report.from_json` refuses format 1,
  which no release wrote.

### Breaking: the engines, errors and environment variables of 1.x

From the API review before 1.0 (`api-review/PROPOSAL.md`, items 7, 8, 9 and
14).

Engines (A5, J3):

- `sverify.engine.Engine` is `"duckdb"`, `"polars"` or `"spark"`, the
  engines of the 1.x promise ([stability](stability.md)), and
  `sverify.engines.ENGINES`, the engines a `Connection` runs plans on, is
  `("duckdb", "polars")`.
- The `iceberg` extra installs `pyiceberg[pyarrow,sql-sqlite]`, which a
  local SQLite catalog needs.

Errors and warnings (H1–H4):

- `sverify.errors.Unsupported` is `UnsupportedError`, and `NotIncremental`
  is `NotIncrementalError`. The old names, and `sverify.engines.Unsupported`,
  still work in this release with a `DeprecationWarning`:

  ```python
  from sverify.errors import UnsupportedError  # was: Unsupported

  try:
      sv.verify(query)
  except UnsupportedError as e:
      ...
  ```
- `SverifyWarning`, a `UserWarning`, is the base of every warning sverify
  issues: `filterwarnings("error", category=SverifyWarning)` fails a CI job
  on any of them. `@sv.transform(on_unproved="warn")` warns with an
  `UnprovedWarning`, and `on_inferred="warn"` with an `InferredWarning`
  (formerly `sverify.contracts.InferredPreconditionWarning`, which warns);
  each has the `.report`.
- Every `SverifyError` has a `code`, a snake_case string that names what
  failed and stays the same across 1.x: `not_proved`, `unsupported`,
  `precondition_failed`, `route_refused`, … ([`sverify.errors`](../python/src/sverify/errors.py)).
- The API reference documents every error and warning, grouped by the proof,
  the data, running and setup.

Removed (M): the 0.6 aliases `transform(engine=)`, `transform(infer=)`,
`verify(infer=)`, `ContractedTransform.infer`, `Report.run(check_inputs=)`,
`Report.needs_text()`, `Report.needs_lines()`, `Node.plan`,
`route="reference"`, `to_sql(tie_free=)` and `run_spark(tie_free=)`.
`ContractedTransform` takes every argument after the function by keyword
(`@sv.transform` builds it).

Environment variables (J1, J2):

- `SVERIFY_CHECKER` is the path to a `substrait-check` binary, where it was
  `SVERIFY_CHECK`, which still works with a `DeprecationWarning`.
  `SVERIFY_PREBUILT_CHECKER` replaces `SVERIFY_PREBUILT_CHECK`, which is
  read too.
- `SVERIFY_TEMP_DIRECTORY` sets DuckDB's `temp_directory`, where it was
  `SVERIFY_SPILL_DIRECTORY` (0.6), which still works with a
  `DeprecationWarning`.
- The guide lists every variable with its flag and its Python keyword
  ([environment variables](how-to-command-line.md#environment-variables)).

### Breaking: `Report` before 1.0: one record for needed preconditions, internal fields, `reproducible=` (1.0 API review B1, B4, B5, E1, F6)

From the 1.0 API review (`api-review/PROPOSAL.md`). Every released name
below still works in this release with a `DeprecationWarning`, and goes in
the next.

One record for the preconditions a proof needs (B1):

- `Needed` gains `condition`, the precondition ready for `requires=` (an
  Ibis deferred for an Ibis transform, a SQL string for a SQL one), and
  `text`, the precondition in words with where it comes from and the fixes.
- `report.suggested_requires` is the whole `requires=` mapping: the stated
  preconditions and the inferred ones, ready to pass to `verify` again or to
  paste into a decorator.
- `Issue.needs` is a list of `Needed`, the preconditions that rule the issue
  out. `Issue.suggested` warns; the labels `Issue.needs` used to hold are
  internal.
- `report.suggestions` maps each unproved postcondition's label to a list of
  `Needed`. It used to map it to labels per table.
- `report.needed`, `report.needed_text`, `report.needed_conditions`,
  `Report.needs_text()` and `needs_lines()` warn: read `report.needs`, or
  `report.suggested_requires` for the whole mapping. The report JSON keeps
  its keys.

Internal fields (B4, E1):

- `Report` keeps public `requires`, `ensures`, `facts`, `not_null`,
  `deterministic`, `issues`, `assumed`, `rows`, `semantics`, `observation`,
  `routes`, `output`, `ties`, `inputs` and `internal_plan`, with the
  properties `verdict`, `proved`, `unproved`, `needs`, `errors`, `notes`,
  `suggestions` and `suggested_requires`. Its other fields (`guard_free`,
  `unchecked`, `optimized`, `rewrites`, `inferred`, `implied`, `params`,
  `hints`, `tie_places`, `floats_on`, `epsilon`, `depends`, `transfer`,
  `dialect`, …) have an underscore; the old names warn. `report.plan` is
  `report.internal_plan`, as on a node. `str(report)` and `report.to_json()`
  say what they held. The constructor is internal.
- The sinks' `view` and `keeps_retired`, `IcebergSink.create_options_ignored`,
  the sources' `hi_slack` and `SinkChange.native` have an underscore; the
  old names warn. A custom sink still says `keeps_retired = True`.
- `FlightLog` is `sverify.testing.FlightLog`; `sverify.io.FlightLog` warns.

`reproducible=` as the one knob (B5, F6):

- `Report.run(deterministic=True)` and `routes.choose(deterministic=True)`
  warn: write `reproducible=sv.equivalent()`. `report.deterministic` stays
  as the fact.
- On Spark, `Report.run` and a stored node's refresh pass a proved report's
  `deterministic` to the SQL writer, so a window with no ties (a key on its
  partition and order columns) runs there; it used to be refused.
- `sverify.engines.run_sharded` takes `reproducible=`, an `sv.equivalent(...)`
  as the sinks take it: `floats="plan"` splits `SUM` and `AVG` of doubles
  within the proved bound, and `floats=sv.within(...)` splits them and raises
  where a row's bound exceeds the tolerance. `float_order=` warns
  (`"any"` is `floats="plan"`); `tolerance=True` still returns the bounds.

### The SQL lift reads VALUES, UNPIVOT and ASOF joins

Three relations of the 1.0 coverage targets
([docs/coverage-targets.md](coverage-targets.md)) now lift from DuckDB
SQL and verify:

- `VALUES` in `FROM` and as a CTE, each column at the common type of its rows
  as DuckDB types it, named `col0`, `col1`, … without an alias
  ([#803](https://github.com/AlexanderNenninger/substrait-lean/issues/803)).
- `UNPIVOT [INCLUDE NULLS] (v FOR k IN (a, b AS 'x'))`, and the `UNNEST` of
  lists written out side by side (`unnest(['a', 'b']), unnest([a, b])`), as
  the `UNION ALL` they mean. Ibis's `pivot_longer` becomes the same union, so
  the catalogue's `dbt-unpivot-longer` verifies
  ([#804](https://github.com/AlexanderNenninger/substrait-lean/issues/804)).
- `ASOF [LEFT] JOIN` with `>=`, `>`, `<=` or `<`, written as
  `sverify.asof_join` writes it: a range join ranked by `ROW_NUMBER` per left
  row. Right rows that tie on the time leave the match to the engine, so the
  plan is reported as not deterministic
  ([#805](https://github.com/AlexanderNenninger/substrait-lean/issues/805)).

The lift no longer runs SQLGlot's type annotation, which nothing read, and
resolves each column type once: a lift takes a fifth less time.

Three fixes the replay of the new queries turned up:

- A RANGE frame's bounds overflow as in DuckDB: it computes `key ± offset`
  in an integer key's type and raises where a bound leaves it; the plan
  raises there too.
- A GROUP BY key that is the alias of a constant (`7 AS k … GROUPING SETS
  ((k), ())`) is that select column; the lift read the position `qualify`
  writes for it as the constant 1.
- `arg_min(x, y, n)` and `arg_max(x, y, n)`, which return lists of the `n`
  best, are refused; the lift dropped `n`.

### Spark and Snowflake run the RANGE frame guard

The guard the SQL lift writes on a `RANGE` frame with offsets over an integer
key, whose bounds DuckDB computes in the key's type
([#805](https://github.com/AlexanderNenninger/substrait-lean/issues/805)),
runs on Spark and Snowflake as well as DuckDB. Every such frame was refused
there. The date guards of `make_date` of columns
([#809](https://github.com/AlexanderNenninger/substrait-lean/issues/809))
stay DuckDB's, and their refusal says why: Spark's SQL of them exhausts its
JVM's heap, Snowflake's grows to 208 MB.

### Casts from VARCHAR, and TRY_CAST of strings

`CAST(s AS BIGINT)` (and the narrower integers), `DOUBLE`, `BOOLEAN`, `DATE`
and `TIMESTAMP` of a string column lift and verify, with DuckDB's rules:
spaces around, signs, fractions and exponents, `inf` and `nan`, the boolean
words, ISO dates and times
([#806](https://github.com/AlexanderNenninger/substrait-lean/issues/806),
[`duckdb-cast-varchar`](../engines/duckdb/facts/duckdb-cast-varchar.json)).
`CAST` raises on a string DuckDB rejects, which `verify` reports as a domain
error; `TRY_CAST` is NULL there, so `TRY_CAST(value AS DOUBLE)` reads
numbers stored as text with flags such as `12.3 p` or `:` for missing. The
Ibis API's `cast` and `try_cast` of a string verify too. They are black
boxes that run on DuckDB; other engines refuse them until #271. A string
to a DECIMAL is still refused (#27).

### A DATE as a TIMESTAMP, and more temporal functions in SQL

The model casts a DATE to a TIMESTAMP, its midnight, and a timestamp to its
microseconds since 1970. So `CAST(d AS TIMESTAMP)`, `date_trunc` of a DATE
column and `DATE ± INTERVAL`, which DuckDB types as TIMESTAMPs, lift and
verify as output columns and in aggregates, and a DATE column compares with
a timestamp ([#807](https://github.com/AlexanderNenninger/substrait-lean/issues/807)).
The SQL lift reads `date_diff` in every unit from microseconds to years,
`epoch`, `extract(epoch …)`, `epoch_us`, `make_date`, `last_day`, `dayname`,
`monthname`, `isodow` and `isoyear`, and the Ibis API's `ibis.date` of
columns verifies
([#809](https://github.com/AlexanderNenninger/substrait-lean/issues/809)).
The new casts and `make_date` of columns run on DuckDB; other engines refuse
them until #271.

Writing a DATE's parts for DuckDB takes `date_part` of the date itself, three
times faster on 5,000,000 dates.

### The SQL lift reads regular expressions, padding and splitting

`sv.sql` queries and dbt models may use `regexp_matches`,
`regexp_full_match`, `regexp_extract`, `regexp_replace`, `right`, `lpad`,
`rpad`, `split_part`, `string_split(s, sep)[n]` and `concat_ws`, as the Ibis
API already could
([#808](https://github.com/AlexanderNenninger/substrait-lean/issues/808)).
`string_split` is a new black box, which Lean evaluates; like the other black
boxes, it runs on DuckDB and other engines refuse it until #271.

### Regular expressions in SQL: the operator `~` is refused

`s ~ p` and `s !~ p` are refused with a hint to write `regexp_matches(s, p)`:
DuckDB's `~` matches anywhere in the string, and SQLGlot reads it as
`regexp_full_match`
([SG-10](upstream/bugs/SG-10.json)). Patterns outside the supported subset
and `regexp_extract` groups past 9, where DuckDB raises, are refused when
the SQL is lifted
([#808](https://github.com/AlexanderNenninger/substrait-lean/issues/808)).

### The SQL lift reads ordered aggregates, IGNORE NULLS, interval frames and list functions

Six constructs of the 1.0 coverage targets
([docs/coverage-targets.md](coverage-targets.md)) now lift from DuckDB
SQL, verify and run on DuckDB; other engines refuse the new functions
([#271](https://github.com/AlexanderNenninger/substrait-lean/issues/271)):

- `string_agg(x, sep ORDER BY …)` (`listagg`, `group_concat`), `list(x ORDER
  BY …)` (`array_agg`), `bool_and`, `bool_or`, and `first`/`last` with
  `ORDER BY`. DuckDB's `list`, `first` and `last` keep NULLs, and so does the
  plan ([#810](https://github.com/AlexanderNenninger/substrait-lean/issues/810)).
- `first_value(x IGNORE NULLS)` and `last_value(x IGNORE NULLS)`, the last
  observation carried forward, and `RANGE` frames with an `INTERVAL` of days
  or less over a timestamp or a date
  ([#811](https://github.com/AlexanderNenninger/substrait-lean/issues/811)).
- `len`, `array_length`, `list_contains` (`list_has`), `list_position`,
  `list_concat` and lists of computed elements (`[qty, id]`), modelled in Lean
  as DuckDB 2.0 computes them
  ([#812](https://github.com/AlexanderNenninger/substrait-lean/issues/812)).

DuckDB's SQL for `first` and `last` (the Ibis producer's `first()`, `last()`
and `arg_min`) is DuckDB's own `first(x ORDER BY …) FILTER (WHERE x IS NOT
NULL)`, without gathering each group's values into a list: 4 times faster on
5 million rows.

`agg(x) EXPORT_STATE` is refused: SQLGlot reads `EXPORT_STATE` as the
aggregate's alias, and the lift took the value for the state
([SG-9](upstream/bugs/SG-9.json)).

### Snowflake SQL: time frames and set operations

Sverify's Snowflake SQL changes for two kinds of plan (Snowflake behaviour
recorded privately, #849):

- A `RANGE` frame with offsets over a timestamp (a rolling window of five
  minutes) orders by the key in microseconds since the epoch and takes the
  offset as that number, exactly.
- `INTERSECT` and `EXCEPT`, whose rows compare with NULL equal to NULL, write
  the comparison as Snowflake's `EQUAL_NULL`.

### Fixes

- Sverify's Snowflake SQL for a window `SUM` or `AVG` of doubles over a
  moving frame could give a value outside the plan's bound (Snowflake
  behaviour recorded privately). Such a frame's values are now collected
  (`ARRAY_AGG`) and added anew (`REDUCE`), within the plan's bound. Running
  and whole-partition sums keep Snowflake's `SUM`.

### DataFusion is no longer supported

Breaking: sverify no longer runs plans on DataFusion. The `datafusion` extra
is gone, so `pip install 'sverify[datafusion]'` fails; `engine="datafusion"`
raises "unknown engine"; and `sverify.engines.run_substrait_json`, the
checker's `--write-datafusion` and `ProfilePlugin.optional` are removed. Run
plans on DuckDB, Polars or Spark, or export them for any Substrait consumer
with `Report.to_substrait`. The DataFusion bugs sverify found stay recorded
in `upstream/bugs/DF-*.json`
([#868](https://github.com/AlexanderNenninger/substrait-lean/issues/868)).

### Breaking: a call's preconditions come back on its report

A contracted transform's call reports how it established each precondition
on a bound input (from the schema, from table metadata, or on the data) in
`Report.preconditions`, a list of `Discharged`, on the call's own report
(`transform.report`). A refresh reports its own in
`StageRefresh.preconditions`, as before
([#884](https://github.com/AlexanderNenninger/substrait-lean/issues/884)).

Moves:

- `ContractedTransform.last_preconditions`, deprecated since 0.6, is removed.
  Read `transform.report.preconditions`, or a refresh's
  `StageRefresh.preconditions`. The transform no longer keeps the last
  call's preconditions as state of its own, which a later call overwrote.

### Outputs keep credentials, data rows and stack traces to themselves

Sverify's outputs can go to CI artifacts, issues, a published catalog and a
lineage server, so three defaults changed (#887):

- Data rows are opt-in. `Refresh.to_json()` writes `"examples": []` for each
  quarantine entry unless called with `examples=True`, and
  `Refresh.alert()` gives counts, conditions and where the rows are, with
  the rows themselves only for `alert(rows=True)`. `sverify refresh` takes
  `--examples` for both. `PreconditionError.rows` and
  `QuarantineReport.examples` still hold the rows in the process.
- The OpenLineage FAIL event of a refresh that raised carries the
  exception's type, and its text only for sverify's own errors; the stack
  trace comes with `Lineage(trace=True)`. Before, every FAIL event carried
  the exception's text and the full trace.
- Every URI sverify records is written without userinfo, query string or
  fragment: a sink's `location`, `started`, `credentials[].location`, the
  ODCS `physicalName`, the OpenLineage namespace and `repr(Lineage)`. The
  user part of an Azure URI (`abfss://container@account...`), the
  container, stays. A URI that holds credentials in its userinfo counts
  as inline values, and `sverify check` warns `[inline_credentials]`.

The pipeline template's catalog publishes each table's contract record
without `cursors`, `table_ids` and `digests`, which only a resume reads.
`Source.restore` and `sink-contract.schema.json` say that a cursor is
stored in clear in the sink's table and must not be a credential.

### Observations have a meaning in Lean

Equality up to an observation is now a Lean relation, `Relation.Equiv`
(`core/Sverify/Core/ObsEquiv.lean`), and `Relation.Equiv_mono` proves that a finer
observation's equality implies a coarser one's, the order `Observation.refines`
computes (D18, #896). `substrait-check --options` reports each component's
levels and their order, and a test checks the Python order against it.

### Rewrites refine up to an observation

`Rel.Refines` was inclusion up to the order of rows, which let an unsorted
plan refine its `ORDER BY` twin. Refinement now names its observation,
`Rel.RefinesUpTo` (#897): `Rel.Refines` is exact and keeps the order an
`ORDER BY` fixes, and `Rel.RefinesBag` is the old relation. `optimize`'s
rewrites refine the plan up to the order of rows (`Rel.optimize_refines`).

### The checker says what a postcondition depends on

The checker now reports, for each postcondition, the components of an
observation its value depends on, from the columns it reads (#898).
`CheckedCondition.ignores` reads them, and Lean proves that a condition
depending on none of the components the observation ignores holds on every
result equal up to the observation (`Expr.robust_of_depends`). A comparison
narrowed by a tolerance is proved the same way (`Expr.narrow_sound`).

### Postconditions on every allowed result

`contract_sound_allowed` proves a postcondition on every result the
reference allows, every order and grouping of a double `SUM` or `AVG` among
them, where the plan reads no open sum to choose its rows (#899). The report
marks such a postcondition `CheckedCondition.allowed`: one on a plan without
open sums, or one that reads no open sum of an aggregate. Comparisons of the
open sums themselves follow with the tolerance's bound (#929).

### A verified contract holds on each engine's model, in Lean

- `Engine.contract_sound` proves that a contract verified under the reference
  holds on the rows the models of DuckDB, Polars, Spark and the reference
  compute for the translated plan, unless it raises
  ([#900](https://github.com/AlexanderNenninger/substrait-lean/issues/900)).
  Each engine's bridge, `Engine.Sound`, is a theorem (`SubstraitLean/EngineSound.lean`).
  The engine's actual output rests on the trusted claim `Engine.Runs` and the
  transfer check (`Engine.contract_sound_runs`). The check fails today at
  `sum_order`, `stat_algo`, `quantile_interp` and `zero_sign` on every engine,
  `null_order` without a preference on Polars and Spark, and integer overflow
  on Polars; the tolerance form for those is #900's PR 3.

### A faster contract check

The checker analyses each subplan once, bottom-up
([#903](https://github.com/AlexanderNenninger/substrait-lean/issues/903)).
Before, it walked a plan's inputs again at every filter and projection. On
the catalogue's contract requests `verify` spends about a fifth of the
checker time it did: the deepest join trees go from 1.0 s to 0.14 s, and a
chain of 40 projections from 0.34 s to 0.11 s. Results are unchanged:
`Rel.lane_eq` proves the one pass computes the same analysis.

### `SUM` and `AVG` of doubles are the exact sum rounded once (D25)

The reference's `SUM` of doubles is now the exact sum of the values rounded
once to the nearest double, and `AVG` the exact mean rounded once
([#915](https://github.com/AlexanderNenninger/substrait-lean/issues/915), epic
[#919](https://github.com/AlexanderNenninger/substrait-lean/issues/919)). It no
longer depends on the order of the rows, so a plan with double sums leaves the
engine no choice but the row order (`Rel.detPlan`), and its contracts hold of
every result the reference allows. Results can differ from 0.7 by an ulp: the
mean of three `0.1` is now `0.1`. Engines run as before, within the plan's
bound, which is now the engine's order plus half an ulp in place of twice the
order's bound, so `Report.epsilon` halves. A `GROUP BY` on the split key shards
a double `SUM` exactly, and `run_sharded` reports the larger of the two proved
tolerances of a split double sum.

### Engines run `SUM` and `AVG` of doubles natively

With the reference's correctly rounded sum (D25), no engine needs to add
doubles in Lean's order
([#917](https://github.com/AlexanderNenninger/substrait-lean/issues/917)).
DuckDB's SQL writes plain `SUM` where it emulated the order with
`list_reduce`, Spark's plain `SUM` where it sorted the values first, and
Snowflake and Spark no longer refuse a `SUM` or `AVG` of doubles, grouped or
not. Every engine's result is within the plan's bound of the reference
(`Report.epsilon`, `StdModel.epsilon_sum_cr`). A double `SUM` over 10⁷ rows on
DuckDB takes 0.02 s, down from 13.4 s. Windows over a Spark or Snowflake table
still need a proved `deterministic=True`, for their row order.

### CORR's missing bound says what would give one

`Report.epsilon` gives a `CORR` column no bound, as before; its reason now
states D30's decision: a bound needs a lower bound on both sides'
variances, stated by the user and checked by the run, and without one only
`[-1, 1]` holds and a tolerance on it is tested (#918). Polars's `VAR_*`
row cites a fuzzed bound of `1.03 · n·u·√(Q'S)` (`polars-var-bound`).

### DuckDB's variance NaN guard is proved

DuckDB gives `0.0` for `VAR_POP` and `STDDEV_POP` of a lone NaN
([DD-3](upstream/bugs/DD-3.json)), where the reference gives NaN. Sverify's
SQL has returned NaN there since #54 and #1141; the DuckDB profile now names
that guard as the shim `nan_through` of its `agg.var` `stat_algo` row, with
its soundness lemma `Stat.nanGuard_varStat` (#918). `--options` and the
realizability table list it as DuckDB's fourth shim.

### Incremental `SUM` and `AVG` of doubles, exactly

A view that ends in `SUM` or `AVG` of `DOUBLE` per group is now maintained
from an exact state (the count, the exact sum and the NaN and infinity
counts of each group) instead of recomputing the groups a batch touches. Its
value is the correctly rounded sum of the current rows after any sequence of
inserts and deletes, with no drift, which Lean proves
(`LinearAgg.fsum_no_drift`, #918). `LinearAgg.aggregate_maintained` now
covers any measure with a linear state, `COUNT` and `SUM` among them. A
`SUM` of `FLOAT`, or of doubles beside a `MIN` or `MAX`, still recomputes
the touched groups. A prototype on DuckDB (`python -m sverify_dev.ivm_float_sum`)
measures the drift a running double sum accumulates instead.

### Incremental `VAR`, `STDDEV`, `COVAR` and `CORR` of doubles, exactly

A view that ends in `VAR`, `STDDEV`, `COVAR` or `CORR` of `DOUBLE` per group
is now maintained from its exact moments (the count, `Σx`, `Σx²`, and for a
pair `Σy`, `Σxy`, `Σy²`) instead of recomputing the groups a batch touches.
Its value is D30's, the exact moments rounded once, after any sequence of
inserts and deletes, which Lean proves (`LinearAgg.no_drift`,
`varState_sound`, `covState_sound`, `corrState_sound`, #918).

### Bounds for statistical aggregates

- `Report.epsilon` gives `COVAR_SAMP` and `COVAR_POP` columns a bound, from
  the ranges of the pair's two sides, and marks a `VAR_*` or `COVAR_*`
  bound proved on the engines whose algorithm a theorem covers (DuckDB and
  Spark, `epsilon_var_cr` and `epsilon_cov_cr`; `"proved_on"`); on Polars it
  is tested. A `CORR` column has no bound, and says why (#918).
- Snowflake's `VAR_*` and `STDDEV_*` of doubles are written again, on values
  shifted by their group's mean ([#1023](https://github.com/AlexanderNenninger/substrait-lean/issues/1023)),
  where the plain formula cancels catastrophically. A `DISTINCT` one is
  still refused.

### `VAR`, `STDDEV`, `COVAR` and `CORR` are the exact moments rounded once (D30)

The reference's statistical aggregates of doubles are now one value each: the
exact moments of the values (`n`, `Σx`, `Σx²`, `Σxy`) rounded once
([#918](https://github.com/AlexanderNenninger/substrait-lean/issues/918)). They
no longer leave the engine a choice, so contracts over them hold of every
result the reference allows, and three axioms (`varOf_props`, `covOf_props`,
`corrOf_props`) are retired. Engines keep their own algorithms, within the
plan's bound: their rows are `approx`, `Report.epsilon` reports a bound for
variance and deviation columns, and the written SQL clamps a variance at `0`
and a correlation to `[-1, 1]`. Over a window, DuckDB runs its own `VAR_*` and
`STDDEV_*`, with no bound on the column yet (#1032). Results can differ by an
ulp from 0.7's.

### Values carry their kind

The Lean model's `Value` has a constructor per kind: integers, doubles,
dates, timestamps, times of day, decimals with their scale, strings, lists
and structs ([D29](decisions.md#d29-a-value-has-its-kind),
[#923](https://github.com/AlexanderNenninger/substrait-lean/issues/923)).
A double no longer passes for an integer or a timestamp for a date: a
function of one kind gives NULL on another, comparisons take values of one
kind, and contracts track the kind of a column's numbers. `SUM` of decimals
of one scale is a decimal of that scale, whatever the order of the rows.

### A kind checker, and lambdas that read the row

The checker infers each column's kind and refuses a plan whose functions do
not fit their arguments (`+` of a double, a cast of a timestamp as a double),
with `well-kinded: no` and exit code 2. `Rel.kinds_sound` proves that a
well-kinded plan evaluates to values of its kinds, so the parser is no longer
trusted for typing ([#924](https://github.com/AlexanderNenninger/substrait-lean/issues/924)).

Lambdas have lexical scope ([D28](decisions.md#d28-lambdas-have-lexical-scope)):
a body of `any_match`, `all_match`, `transform` or `filter` may read the
row's columns and an outer lambda's parameter. Plans that read only the
parameter keep their meaning; Polars still runs only those.

### Contracts on list and struct columns

The checker now describes a list column by its length and its elements, and
a struct column by its fields ([#925](https://github.com/AlexanderNenninger/substrait-lean/issues/925)).
Bounds and NOT NULL pass through `cardinality` (Ibis `length()`), `map`,
`filter`, list elements and `unnest`, so postconditions such as
`_.tags.length() <= 5`, NOT NULL elements after `map(lambda x:
x.fill_null(0))` or an element bound after `unnest` are proved. A
precondition on `length()` or a declared element type (`array<int64>`)
bounds the elements and lengths it starts from. The facts text names lists
("a list (length ≤ 5; of a string or NULL)"). Relations between the
elements of one list are not described (`docs/nested-values.md`).

### A LIMIT without an ORDER BY says how to fix its refresh

A `refresh` refuses a plan whose `LIMIT` has no `ORDER BY`, since a rerun may
take other rows, and the refusal now says to order the rows before the
`LIMIT` by a key ([#928](https://github.com/AlexanderNenninger/substrait-lean/issues/928)).
`verify` and `run` allow such a plan, and the proofs hold for every choice of
rows (`Rel.Bags`, `SubstraitLean/Seam.lean`). A route reads DuckDB's settings
in one query (0.86 ms to 0.25 ms).

### Double arithmetic is exact, rounded once (D31)

Sverify's reference now defines `+`, `−`, `×` and `÷` of doubles as the exact
result rounded once to binary64, to nearest with ties to even
([D31](decisions.md#d31-double-arithmetic-is-exact-rounded-once),
[#929](https://github.com/AlexanderNenninger/substrait-lean/issues/929)). No
result changes on an IEEE 754 engine. The eight trusted axioms about one
double operation (#582) are now theorems, so a contract over double
arithmetic rests on Lean's standard axioms. The checker computes these
operations on integers and checks them against native doubles on every
build.

### Contracts on double sums proved on Polars and Spark

- The route of a contract on a double `SUM` or `AVG` with a row cap
  (`sv.max_rows(n)`) now has evidence `proved` on Polars and Spark where its
  other rows are proved
  ([#929](https://github.com/AlexanderNenninger/substrait-lean/issues/929)).
  Before, the engine's rounding of each addition rested on a probe. The plan's
  bound, `StdModel.epsilon_sum_cr`, holds whatever tie rule the engine rounds
  with. In the contract census, Spark's proved contracts go from 3 to 7 and
  Polars's from 1 to 4. DuckDB's stay tested on its `nan_creation` and
  `float_overflow` rows.
- Fixed: a shim no longer hides a plan's bound on doubles. DuckDB's `VAR`
  and `STDDEV` row shims NaN only (`nan_through`), yet a contract asking
  `sv.within(rel=1e-9)` of a variance whose bound is `abs = 1.78e-7` was
  accepted on DuckDB. It is now refused there, as on the other engines, with
  the tolerance that the bound does meet.

### Tolerance composition: double `SUM` and `AVG` summed over rows

- The `M₁` fold (`Rel.tol1`, `Rel.plan_nearL1`) now bounds a `SUM` or `AVG`
  of a tolerated double grouped by exact keys: the column's budget once, plus
  a cost per input row
  ([#929](https://github.com/AlexanderNenninger/substrait-lean/issues/929)).
  Proofs only: no route or report changes.

### Thresholds on double sums run, checked on the data

- A filter on a double `SUM` or `AVG` against a constant (`HAVING SUM(amount) > 1000`),
  or on a row's value against its partition's window `SUM` or `AVG`
  (`value > AVG(value) OVER (PARTITION BY sensor)`),
  is no longer refused on DuckDB, Polars and Spark when no static bound
  decides it ([#929](https://github.com/AlexanderNenninger/substrait-lean/issues/929)).
  The run first checks, per group, that the engine's sum is farther from the
  threshold than twice its bound, a bound from the group's count and
  `Σ|x|` (`StdModel.margin_check`). Then the engine keeps the reference's
  groups. A group that fails refuses the run with a `PreconditionError` that
  counts them; with `verify(on_inferred="warn")` the run warns, keeps them
  with the count in the warning. `on_inferred="off"`
  refuses the plan, as before.
- The check and the plan read their inputs twice, so the run requires one
  snapshot: an Arrow table, a table DuckDB holds, or a Delta or Iceberg table
  at one version. An input of another kind warns, and refuses the run with
  `reproducible=`.

### The margin check is proved in the core's doubles

- The margin check of a threshold on a double `SUM` or `AVG`
  ([#929](https://github.com/AlexanderNenninger/substrait-lean/issues/929)) is
  proved against `Rel.AllowedP`'s sums and means in the core's own doubles
  (`MarginSound.lean`): a group the check passes has every sum or mean an
  engine's `sum_order` allows, and the reference's, on one side of the
  threshold. Its constants are defined once, as codes the check and the proof
  share. What stays trusted is that the check and the plan read the same rows
  from one snapshot, and that a group's `Σ|x|` stays below a quarter of the
  largest double.
- `AvgOrder.bound` gives an engine's double `AVG` a computable range (D35),
  as `SumOrder.bound` does for `SUM`.

### Tolerances compose along a plan

Sverify proves that a result within a tolerance of the reference in its double columns stays within a computed tolerance after each operator of a plan, and node after node in a pipeline (`Rel.plan_near`, `Rel.pipeline_near` in `SubstraitLean/Lipschitz.lean`, [#929](https://github.com/AlexanderNenninger/substrait-lean/issues/929)). A filter, join key, group key or `DISTINCT` on a tolerated column has no such bound and is left out. `sverify.testing.allows_rows` indexes the choice rows on their fixed columns: 2,000 rows take 3 ms instead of 2.1 s.

### Double SUM and AVG bounds round once

The checker bounds a double `SUM` and `AVG` as D25 computes them, rounded
once: a mean of values in `[0, 100]` is in `[0, 100]`, with or without a row
cap, and a sum of at most `n` values in `[0, 100]` is in `[0, 100 n]`
([#929](https://github.com/AlexanderNenninger/substrait-lean/issues/929)).
Exact postconditions such as `_.m.between(0, 100)` on an average are proved
where they needed `sv.approx` before, and casts of means need no row cap.

### A new connection no longer inherits a dead one's table facts

The metadata facts of a table read from a table format were kept by the
`id` of its connection's backend. Once that connection was gone, a new
connection could get the same `id` and take its facts for its own table of
the same name: a row-count fact then discharged a `rows_per` or `max_rows`
precondition the data broke
([#938](https://github.com/AlexanderNenninger/substrait-lean/pull/938)).
Each entry now holds a weak reference to its backend, and a dead backend's
entries are dropped.

### A sink's change lands only on the state it was computed from

When another commit of the same node reached a sink between two refreshes of
a process (a second process refreshing the same sink, or the late commit of
a crashed one after a restart resumed), the process wrote its change since
its own last state on top of that commit. On Delta a row that changed and
changed back stayed in the sink (#963). The process now writes its change
only on top of the record it wrote, skipped to or resumed from, and replaces
the rows otherwise. Found by the TLA+ model of the refresh protocol (#933).

### A sink commits only on the table version it read

A Delta or Iceberg sink's write was conditional on the value of the node's
epoch, which another plan's commit (a deploy) can repeat: a write prepared
against the old plan's rows then landed on the new plan's (#964). The write
now goes through the table `contract()` read, so Delta's conflict check and
Iceberg's snapshot assertion fail it on any commit of the node since, and
Iceberg's retry compares the node's last snapshot, not its epoch. Each write
opens the table once less. Found by the TLA+ model of the refresh protocol
(#933).

### A source that cannot restore is told apart by its contents

A `Source` without `restore` (`from_frame`, for one) numbers its versions by
the reads of the process. Its sinks now record a digest of its contents with
the version:

- A restarted job whose first read has the recorded digest resumes from
  the sink and writes nothing, where it rewrote the whole table on every
  run (#889).
- Two processes that numbered other contents alike no longer take each
  other's commit for their own state: the second numbers its version above
  the sink's and writes its rows (#965).

A node reading a `StaticSource` resumes from its sink after a restart too:
the check of the static tables' digests compared the stored ones with none.
Found by the TLA+ model of the refresh protocol (#933).

### A sink rewrites rows another application changed

When another application changed rows of a Delta or Iceberg sink after the
node's last commit, a restarted job already declined to resume from them,
but the write did not notice: it skipped the state as committed, keeping the
other rows under the node's record, or wrote its next change on top of them
(#966). A refresh now replaces the rows in that case; maintenance that keeps
the rows (compaction, vacuum, table properties) changes nothing. Found by the
TLA+ model of the refresh protocol (#933).

### Engine profiles from outside sverify

A package can add an engine profile without changing sverify: its Lean side
builds a checker over `builtinEngines` and its own `EngineProfile`, checked
by `#check_engine_profiles`, and its Python side registers a
`sverify.profiles.ProfilePlugin` under the entry-point group
`sverify.profiles`. Installed, `verify(semantics=<engine>)` and the routes
take it in, with its settings and version checks ([Engine profiles from
outside](engine-profiles.md#engine-profiles-from-outside)).
`ProfilePluginWarning` reports an entry point that does not load.

### A tolerance on a double column without a bound is no longer reported met

A stated tolerance (`sv.equivalent(floats=sv.within(...))`) on a double
column whose bound the checker can't give, such as a `SUM` of doubles without
a row cap or a value computed from one, passed as met by every engine, and
the plan reported proved. It is now refused there with the reason
(`… has no bound on its distance to the reference …`), and a run on such a
column counts as tested, not proved.

### Fixes

- On Polars, a window `SUM` or `AVG` whose frame holds both `+inf` and `-inf`
  is NaN again, as in the reference and on DuckDB; a merge had made it raise a
  domain error.

## 0.7.1 (2026-11-07)

Two soundness fixes on 0.7.0. Every plan 0.7.0 ran still runs.

### Fixes

- A stated tolerance (`sv.equivalent(floats=sv.within(...))`) on a double
  column whose bound the checker can't give, such as a `SUM` of doubles
  without a row cap or a value computed from one, passed as met by every
  engine, and the plan reported proved. It is now refused there with the
  reason (`… has no bound on its distance to the reference …`), and a run on
  such a column counts as tested ([#1029](https://github.com/AlexanderNenninger/substrait-lean/pull/1029)).
- A window `SUM`, `AVG`, `VARIANCE` or `STDDEV` of doubles was classed
  `exact`: the plan's bound left window functions out
  ([#1032](https://github.com/AlexanderNenninger/substrait-lean/issues/1032)).
  Such a plan still runs. `Report.epsilon` gives the column no bound
  (`"abs": null`, naming #1032), its route is observed on tested evidence,
  and a tolerance stated on the column is refused.

## 0.7.0 (2026-11-05)

0.6.0 was tagged but never published: two tests the release ran against the
installed wheel read repository files the wheel doesn't have, so nothing
reached PyPI. 0.7.0 is the first release of 0.6.0's changes (the 0.6.0
section below), of 0.5.0's, and of these. It is also the first release of
`sverify-dbt`, at the same version. A release's version-bump pull request now
runs the whole wheel test, so a failure like this shows before the tag.

### Breaking changes

Upgrading from 0.4.0, read the 0.6.0 and 0.5.0 sections' breaking changes
too. New in 0.7.0, in the entry "Breaking: sources, sinks and the top level of
1.x" below:

- `StaticSource(table, name=...)` and `sverify.testing.source(..., name=...)`
  need `name=`, and `version` is keyword-only.
- `SourceBatch.kind`, `SourceRefresh.mode` and `SinkWrite.mode` are
  snake_case (`"change_feed"`, `"snapshot_diff"`, `"row_level"`), with no
  deprecation period.
- Renamed keywords and methods on sources and sinks warn and name the new
  form.
- SQL from `node.to_sql(dialect)` and `report.to_sql(dialect)`; one way to
  run on Spark (`sverify.engines.run`); `con.create`, `con.rows`, `con.get`
  and `con.put` replace the table helpers; `substrait_json` lifts under the
  reference semantics by default.
- The `sverify` command's exit codes, flags (`check --fix/--diff/--full`,
  `--format`) and JSON (format 1 of `schemas/cli.schema.json`) change before
  1.x freezes them.

Names deprecated in 0.6.0 and 0.7.0 still work with a `DeprecationWarning`
that names the replacement; they go in 0.8, since 0.6.0 never reached PyPI.

### Coverage targets for 1.0

`docs/coverage-targets.md` lists the SQL and Ibis constructs sverify 1.0 covers, by area, with the ones skipped and the reason for each ([#743](https://github.com/AlexanderNenninger/substrait-lean/issues/743)). `python -m sverify_dev.coverage --targets` prints the share covered, 27 of 60 on 2026-11-05.

### A template repository for pipelines on GitHub

- `templates/pipelines/` holds the contents of a template repository for
  data engineering on your phone
  ([#771](https://github.com/AlexanderNenninger/substrait-lean/issues/771)):
  workflows that prove each pull request's pipelines and comment the
  contract in plain words (`check`), run them on staging data with a
  preview catalog (`preview`), refresh `main`'s on a schedule in a
  `production` environment (`refresh`), publish a catalog to GitHub Pages
  with DuckDB-WASM (`pages`) and open an issue when a refresh fails
  (`alerts`). Tables go to a `data` branch by default, or to your bucket
  through OIDC for enterprise. A worked pipeline keeps Eurostat's
  `nama_10_gdp` up to date, and `CLAUDE.md` with sverify's skills teaches
  Claude Code the loop. CI runs the template's steps on a recorded Eurostat
  response against every change to sverify.

### ODCS contracts

`sverify.odcs` writes a node's contract as an Open Data Contract Standard
document (ODCS v3.2.0) and reads ODCS contracts as conditions
([#791](https://github.com/AlexanderNenninger/substrait-lean/issues/791)).
The export maps NOT NULL columns to `required`, keys to `primaryKey` and
`unique`, value sets, ranges and row caps to quality rules, and the
docstring to descriptions; each rule carries a `sverify` custom property
saying whether it is proved, checked on the data or declared. `odcs.read`
gives the conditions for `requires` or `ensures` and lists, with a warning,
every rule it cannot read. `sverify contract export <file>:<node> --format
odcs` writes it from the command line. YAML needs the new extra
`sverify[odcs]`.

### Breaking: sources, sinks and the top level of 1.x

From the API review before 1.0 (`api-review/PROPOSAL.md`, items 11 and 12).
Each old form below still works in this release with a `DeprecationWarning`
that names the new one, except the snake_case values.

Sources and sinks (E2–E5):

- `contract(version=None)` reads the recorded contract on every source and
  sink: `DeltaSource`, `IcebergSource` (where `version` is a snapshot's
  sequence number, read from the metadata log), `DeltaSink`, `IcebergSink`
  and a `Sink` of your own. `Sink.committed()` is deprecated; a custom sink
  overrides `contract()`, and one that still overrides `committed()` works
  with a warning.
- `DeltaSource.contract(version)` reads the contract recorded up to
  `version`. Before, it returned the latest one, because delta-rs's history
  of a table loaded at an older version lists the latest commits
  ([DL-2](upstream/bugs/DL-2.json)).
- `DeltaSink.maintain(vacuum_retention=)` and
  `IcebergSink.maintain(snapshot_retention=, min_snapshots=)` take the
  constructors' names; `vacuum=` and `expire=` are deprecated. Every
  retention takes a `timedelta` or an ISO 8601 duration such as `"P7D"`.
- `StaticSource(table, name=..., version=...)` and
  `sverify.testing.source(rows, schema, name=...)` need `name=`, and
  `version` is keyword-only: two sources named `"table"` in one pipeline
  would collide.
- `SourceBatch.kind`, `SourceRefresh.mode` and `SinkWrite.mode` are
  snake_case: `"change_feed"`, `"snapshot_diff"`, `"row_level"`. Code that
  matches `"change feed"`, `"snapshot diff"` or `"row-level"` changes; the
  printed reports read as before.

The top level (A1–A4, A6):

- `Changes` is `sverify.io.Changes`, beside `StaticSource`, and
  `sv.from_substrait(data)` is `sv.Report.from_substrait(data)`, beside
  `Report.from_json`.

  ```python
  from sverify.io import Changes  # was: sv.Changes

  orders.apply(Changes(inserts=[(3, "cy", 50)]))
  report = sv.Report.from_substrait(exported)  # was: sv.from_substrait
  ```
- `sv.rows_per("customer", "day", at_most=3)` takes its columns as `unique`
  and `key` do; `rows_per(["customer", "day"], 3)` is deprecated.
- `sv.arrives_within("ts", "PT15M")` takes the lateness as a `timedelta` or
  an ISO 8601 duration; `days=`, `hours=`, `minutes=` and `seconds=` are
  deprecated.
- `sv.approx(cond, rel=, abs=, ulps=)` takes the tolerances of `sv.within`;
  the comparison moves by the largest of them, and by `rel=1e-6` when none
  is given.
- `sv.sql(query, name="orders")` names the chained table, the word every
  source uses; `as_=` is deprecated. `semantics` is typed as `Semantics`.
- A transform's report is `transform.report`, as a node's is
  `node.report`; `last_report` is deprecated, and `last_preconditions`
  (the refresh report says how each precondition was established).

### Repeated terms written once

A term a written plan computes in several places, `CASE` branches among
them, is now computed once as a column when the plan evaluates it on every
row anyway (#821, `Expr.repeated` in `SubstraitLean/Bind.lean`). Ibis's
`find` with a start drops from 66 kB of Snowflake SQL to 3 kB, and
`day_of_week.full_name()` from 11 kB to 2 kB on DuckDB and Spark.

### Smaller written SQL

Sverify binds the arguments that its guards would copy to columns before it
writes a plan (`SubstraitLean/Bind.lean`, #821): a nested date or double
operation, or an aggregate's argument, is computed once in a projection
below and read by name. The `month end` query of #821 drops from 51 kB of
Spark SQL to 7 kB, and the catalogue's largest Snowflake statement from
547 kB to 16 kB. `Rel.evalI_bindArgs` and `Rel.raises_bindArgs` prove
that the plan computes the same rows and raises the same errors on every
engine.

### Breaking: SQL from a node or a report, one way to run on Spark, `Connection` methods (api-review F1 to F4)

From the API review before 1.0
([#795](https://github.com/AlexanderNenninger/substrait-lean/pull/795),
`api-review/PROPOSAL.md` F1 to F4). The deprecated names still work in
0.7 with a `DeprecationWarning` that names the replacement, and go in 0.8.

- `node.to_sql(dialect)` and `report.to_sql(dialect)` write the plan a proof
  checked as DuckDB, Snowflake or Spark SQL (`"duckdb"`, `"snowflake"`,
  `"spark"`, or a `Dialect`), with its run-time checks. They refuse a plan
  that is not proved (`UnverifiedRunError`), as `refresh` and `run` do, and a
  report's `deterministic` lets windows run without a row-order tiebreak.
  Before, the way to SQL was `to_sql(json.loads(node.internal_plan), dialect)`.
- `con.create(name, schema, rows)` and `con.rows(name)` replace
  `sverify.engines.create_table(con, name, schema, rows)` and
  `table_rows(con, name)`, which warn.
- `Connection.arrow` and `Connection.ibis` are deprecated: `con.get(name)`,
  `con.rows(name)` and `con.put(name, table)` read and write the tables, and
  `con.table(name).get_backend()` is the Ibis backend, for SQL of your own.
- `sverify.engines.run(con, plan, "spark")`, or a Spark session as the
  engine, is the one way to run a plan on Spark; `run_spark(plan, tables)`
  warns. A window without a row order runs on Spark when the contract
  states its order key (`sv.unique(...)`), through `node.to_sql("spark")`
  or `report.to_sql("spark")`; `run` takes no tie flag.
- `sverify.engines.substrait_json(con, sql)` now lifts the SQL under the
  reference semantics, as `sv.verify` and `sv.sql` do. Pass
  `semantics="duckdb"` for what DuckDB computes, the old default.
- The API reference documents `Dialect` by its fields (`name`, `guards`,
  `finite`, `decimals`). Its SQL-writing methods, subclasses of it, and the
  plan layer (`to_sql`, `substrait_json`, `written_plan`,
  `run_substrait_json`, `delta_plans`) are outside the 1.x promise
  ([docs/stability.md](stability.md)).

Migration:

```python
# before
from sverify.engines import SNOWFLAKE, create_table, run_spark, table_rows, to_sql
create_table(con, "orders", schema, rows)
table_rows(con, "orders")
to_sql(json.loads(node.internal_plan), SNOWFLAKE)
run_spark(plan, {"orders": orders_table})
con.ibis.raw_sql("SELECT 1")

# after
con.create("orders", schema, rows)
con.rows("orders")
node.to_sql("snowflake")
run(con, plan, "spark")  # con holds the orders table
con.table("orders").get_backend().raw_sql("SELECT 1")
```

### `round(x, d)` follows DuckDB 2.0 where the result overflows

`round(x, d)` with a negative `d` gives `x` itself where the rounded value
would overflow, as DuckDB 2.0 does (`round(1.5e308, -308)` is `1.5e308`),
where the model gave 0, DuckDB 1.4's answer. The Polars and SQL writers
follow, and the engine fact `duckdb-round-digits-2` supersedes
`duckdb-R15-round-digits`, whose probes missed the case.

### Faster rows in and out of a connection

`con.create`, `con.rows` and the row lists a refresh reads build and read
Arrow tables column by column, without a dictionary per row: 100,000 rows of
four columns go into a table in 22 ms (88 ms before) and out in 71 ms (92 ms
before), with a quarter and three fifths of the Python memory.

### Breaking: the `sverify` command before 1.0 (API review I1–I5)

The command 0.6.0 shipped (#744) changes its exit codes, flags and JSON
before 1.x freezes them
([#797](https://github.com/AlexanderNenninger/substrait-lean/pull/797)):

- Exit codes: 0 proved (a refresh committed every row), 1 not proved,
  2 usage error (argparse's too), 3 unsupported or refused, 4 time or
  memory budget exceeded, 5 a refresh quarantined rows or held a node,
  6 error. In 0.6.0, 2 was refused, 3 budget, 4 error. `sverify --help`
  lists them.
- `sverify suggest <file> [--apply]` is `sverify check <file> --diff` (show)
  and `--fix` (write, then check again).
- `sverify explain <file>:<node>` is `sverify check <file>:<node> --full`;
  `explain` takes codes only.
- Codes are snake case (`may_be_false`), as the report writes them, each with
  a level; `explain` still reads kebab case.
- `--format text|json|github|sarif|junit` (`--output-format`; `--json` is
  `--format json`). `github` writes workflow commands that annotate a pull
  request's lines, `sarif` a SARIF 2.1.0 log for code scanning, `junit` a
  test report
  ([#793](https://github.com/AlexanderNenninger/substrait-lean/issues/793)).
- The JSON is format 1 of `schemas/cli.schema.json`: each node's `name`,
  `nodes`, `status`, `summary` (its third key is `not_proved`), `links` and
  `report`, the node's `Report.to_json()`. The 0.6.0 keys `verdict`,
  `problems`, `needs` and `facts` come from the embedded report.
- `sverify contract export` (#791) follows the same exit codes.
- `import sverify` loads its names on first use: `sverify --help`,
  `--version` and `explain` take 0.1 s, down from 1.3 s.

### The checker's slow cases

- The checker's abstract evaluation no longer evaluates a projection's or an
  aggregate's input once per expression, which grew exponentially with the
  plan's depth: TPC-DS q36 took 56 s per proof and takes 0.8 s, and the
  catalogue's 55 contracts 110 s and 5 s
  ([#825](https://github.com/AlexanderNenninger/substrait-lean/issues/825)).
  A decimal cast's bounds, each table's description and a plan with
  `VALUES` cost less too.

### A faster check: a proof cache, and no search where only ties are open

- Sverify keeps the checker's answers on disk, so the next `verify`,
  `check` or `refresh` of an unchanged transform does not prove it again.
  An entry is keyed by the plans, conditions and profile the checker reads,
  sverify's version and a hash of the checker binary; any change to them
  proves again. The cache is in `SVERIFY_CACHE_DIR` (default
  `~/.cache/sverify`), and `SVERIFY_CACHE=off` turns it off
  ([#825](https://github.com/AlexanderNenninger/substrait-lean/issues/825)).
- A postcondition that only the order of ties leaves open has the reason
  `"ties"` (`CheckedCondition.ties`), and the counterexample search skips
  it ([#691](https://github.com/AlexanderNenninger/substrait-lean/issues/691)).
- A checker request interrupted by the CLI's time budget or Ctrl-C ends
  the checker's process. Before, its answer stayed in the pipe and the next
  request read it as its own.
- The checker speaks protocol 2 (a `--rows` mode for the counterexample
  search): rebuild a checker you set with `SVERIFY_CHECK`.
- CI times every catalogue transform and the tour's notebooks, cold and
  warm, by stage, and fails past the budgets of
  [#745](https://github.com/AlexanderNenninger/substrait-lean/issues/745)
  (`python -m sverify_dev.bench`).

## 0.6.0 (2026-11-05, tagged, not published)

0.5.0 was tagged but never published: a Spark test ran out of memory in the
release's wheel tests, so nothing reached PyPI. 0.6.0 is the first release of
0.5.0's changes (the 0.5.0 section below) and of these. It is also the first
release of `sverify-dbt`, at the same version.

### Breaking changes

Upgrading from 0.4.0, read the 0.5.0 section's breaking changes too. New in
0.6.0, each with its own entry below:

- Fewer knobs for "not proved" and one name per concept (#690, #695):
  `on_inferred="off"` replaces `infer=False`; the route `"reference"` is
  `"translated"`; `@sv.transform(engine=)` is `check_engine=`;
  `Report.run(check_inputs=)` is `check_requires=`; `node.plan` is
  `node.internal_plan`. Renamed keywords warn and go in 0.7. Removed:
  `strict=`, the positional `sv.references`, `Connection.datafusion`.
- A run of an unproved plan raises `UnverifiedRunError`, a
  `VerificationError` and a `RouteError`.
- Every exception sverify raises derives from `sverify.errors.SverifyError`.

### Quarantine: bad rows set aside, the rest flows

A batch that breaks a precondition on a source no longer has to stop the
pipeline ([#184](https://github.com/AlexanderNenninger/substrait-lean/issues/184)).
`on_violation` on `sv.transform` or on a source chooses what a refresh does:

- `"quarantine"` sets the offending rows aside, with the reason, in a table
  next to the node's sink (`<sink>_quarantine`, or `.write(sink,
  quarantine=...)`), and the node runs on the others. A row breaks a row
  condition, or shares its key with another row: every row of a repeated
  key is set aside, so the rule needs no order and a recompute agrees with
  the batches. `Catalog.kept_sound` (`SubstraitLean/Quarantine.lean`)
  proves every precondition holds on the kept rows, so the node's proof
  holds. A delete or update upstream releases rows.
- `"hold"` commits nothing for the batch and holds the node at its
  versions until a later version meets the preconditions. Conditions on a
  table as a whole (`max_rows`, `arrives_within`) hold the node this way
  under quarantine too.
- `"error"` stays the default.

The refresh report says how many rows each refresh set aside, released and
saw deleted, with examples. `Refresh.outcome` (`"ok"`, `"quarantined"`,
`"held"`), `Refresh.alert()` (Markdown for whoever is on call) and
`Refresh.to_json()` (format 1, `sverify/schemas/refresh.schema.json`) are
new, and `Node.quarantined()` returns the rows set aside. `sverify refresh`
exits 5 when rows are quarantined or a node is held, with `status`
`"quarantined"` or `"held"` in its JSON. The quarantine
table's format is stable within 1.x (`sverify/schemas/quarantine.schema.json`,
[docs/stability.md](stability.md)).

`SchemaError` now names the column, the change, the version and the
contract it breaks, with what to do: "`orders.id` became nullable at v12,
and the new rows have NULLs in it; `paid` requires _.id.notnull(). Fix the
upstream, or handle NULLs in `paid` (e.g. `.fill_null(0)`) and relax
`requires`."

### One vocabulary for `on_unproved`, `on_inferred` and `on_violation`

The three `on_*` parameters share their values (the API review's C1): `"error"`
raises, `"warn"` goes on with a warning, `"ignore"` goes on silently,
`"check"` checks on the data at run time, `"off"` infers nothing, and
`on_violation` adds `"quarantine"` and `"hold"`.

- `on_unproved="runtime"` is now `on_unproved="check"`, and
  `on_inferred="silent"` is `on_inferred="ignore"`. The old spellings still
  work for one release, with a `DeprecationWarning`; a report JSON written
  with `"silent"` reads as `"ignore"`.
- `transform(check_requires=False)` with an `on_violation` other than
  `"error"` raises `ValueError`: that setting acts on the checks it turns off.

### Breaking: fewer knobs for "not proved", one name per concept (#690, #695)

From the API critique (#686). Every renamed or removed keyword below still
works in 0.6 with a `DeprecationWarning` that names its replacement, and goes
in 0.7. The names deprecated before 0.5 are gone.

Not proved (#690):

- `on_inferred="off"` replaces `infer=False` on `sv.verify` and
  `@sv.transform`: nothing is inferred or assumed, so a `SUM` that may leave
  64 bits, or a double operation that may overflow to ±inf, is an error.
  `on_inferred` takes `"error"` (the default), `"warn"`, `"silent"` and
  `"off"`. `infer=` warns.
- `@sv.transform(on_unproved="warn")` now lets the node's refreshes run
  unverified, each with an `UnverifiedRunWarning`, where it used to need
  `refresh(unverified=True)` as well.
- A run or refresh of a plan that is not proved raises
  `sverify.errors.UnverifiedRunError`, a `VerificationError`, so
  `except VerificationError` catches every "not proved". It is also a
  `RouteError`, so `except RouteError` still catches it. A refresh's message
  names `refresh(unverified=True)`.
- An assumed `SUM` reads `fits 64 bits in every group (checked at run time:
  the job raises if it does not; on_inferred="off" makes it an error)`, and
  an assumed finite double operation `stays finite on finite inputs (checked
  at run time …)`. Neither says "inferred" any more.
- Removed: `@sv.transform(strict=...)` (deprecated since 0.4),
  `sv.references(col, table, other)` (write `to=`), and
  `sverify.testing.Connection.datafusion` (deprecated since 0.4).
- `node.plan` is `node.internal_plan`: sverify's own form of the plan, with
  its private extension URNs. `Report.to_substrait()` is the portable one.
  `node.plan` warns.

Names (#695):

- The route `"reference"` is `"translated"`: a plan verified under
  `semantics="reference"` runs through the translation to the engine.
  `route="reference"` warns and takes `"translated"`; `Route.kind` is
  `"translated"`.
- A route's line names the route only where it is not `translated`:
  `exact; transfer: verified under semantics="duckdb"; …`.
- Printed output says `semantics="duckdb"` where it said `Profile.duckdb`.
- `@sv.transform(engine=)` is `check_engine=`: where checks on data run.
  `refresh(engine=)` and `run(con, engine)` keep `engine` for where the plan
  runs.
- `Report.run(check_inputs=)` is `check_requires=`, as on `@sv.transform`.
- `sverify.engines.to_sql(tie_free=)` is `deterministic=`, as on
  `Report.run`; `run_spark` too. `to_sql` also takes the plan as a JSON
  string, so `to_sql(node.internal_plan, SNOWFLAKE)` needs no `json.loads`.
- `Node.refresh(engine=None)` and `Group.refresh` default to `None`, DuckDB,
  as `Report.run(engine=None)` defaults to its connection's engine.
- `sv.verify`'s first parameter is `query`, positional-only.
- `report.equivalence` is the equivalence the result is proved up to, by the
  name of `sv.equivalent`; `report.observation` stays.
- `report.needed_text` is a property; `Report.needs_text()` and
  `needs_lines()` warn.
- A refresh report of a stored node is headed by the transform and the sink,
  `daily_revenue → daily:`, where the names differ.
- `summary()` reads `changes from orders v1→v2 (change feed)` where it read
  `orders@v1→v2, Δ trusted (change feed)`.

### Public API additions

- `sverify.__version__` is the installed version, and `dir(sverify)` lists
  `__all__` and `__version__`; the submodules import as before.
- `node.to_substrait()` and `transform.to_substrait()` export the report of
  a node and of a transform's last call, as `report.to_substrait()` does;
  `node.report` is that report.
- `PreconditionError` carries the table (`.source`), the condition
  (`.condition`) and up to ten of the rows that break it as an Arrow table
  (`.rows`).
- `sv.key("id")` states a primary key: `sv.unique("id")` and
  `'"id" IS NOT NULL'`.
- `report.not_null` lists the output columns the checker shows are never NULL, and
  a stored node writes them as NOT NULL columns and records them in its
  contract, with those `ensures` states.
- `report.needed_conditions` gives `report.needs` as conditions ready for
  `requires=`: Ibis deferreds for an Ibis transform, SQL strings for a SQL
  one.
- Every exception sverify raises on purpose derives from
  `sverify.errors.SverifyError`, and keeps its built-in base; the classes
  stay importable where they are defined.
- `isin([0, 1])`, and SQL's `x IN (0, 1)`, of integers that fill a range is
  read as that range, so a column known to lie in it meets the condition.

([#691](https://github.com/AlexanderNenninger/substrait-lean/issues/691))

### The strings a column can hold

Sverify tracks the strings a column can be while they are few (up to 64):
a constant is its string, `s = 'k'` and `s IN ('a', 'b')` narrow a column,
`s <> 'k'` and `NOT IN` take strings out, and `CASE`, `COALESCE`, projections,
joins, grouping and `UNION ALL` carry the sets through. A filter
`status <> 'cancelled'` over a source whose `status` is one of four strings
proves `status IN ('placed', 'shipped', 'returned')`, which is dbt's
`accepted_values`, and a tag that is a constant in each branch of a
`UNION ALL` proves the tag's values. The report's facts name the strings:
"one of the strings 'q1', 'q2', 'q3', 'q4'"
([#708](https://github.com/AlexanderNenninger/substrait-lean/issues/708)).

A key of each branch of a `UNION ALL`, with a column the branches cannot share
a value in (a constant tag, a `GROUPING` level, ranges apart), is a key of the
union. `unique(region, quarter)` over an unpivot by `UNION ALL`, and the
group keys of a rollup written as a union, now prove
([#436](https://github.com/AlexanderNenninger/substrait-lean/issues/436)).

### sverify-dbt lives in this repository and is released with sverify

`sverify-dbt` ([`dbt/`](../dbt/README.md)), which proves a DuckDB dbt
project's data tests and model contracts before the models run, is back in
this repository with its history. From this release on it is published to
PyPI with sverify, at the same version, pinning `sverify==<version>`. The
`dbt` CI job runs its tests, its check of the sample project
(`dbt/examples/shop`, 19 of 26 tests and constraints proved), and
`dbt build` without the proved tests
([#732](https://github.com/AlexanderNenninger/substrait-lean/issues/732),
[#177](https://github.com/AlexanderNenninger/substrait-lean/issues/177)).

### A map of the proofs

[`docs/proofs.md`](proofs.md) names each Lean module's job and the
theorems each guarantee rests on (`contract_sound`, `Rel.keys_sound`, the
delta rules, the engine profiles' shims), with what they trust. Each
generated Lean module's header says how to regenerate it, and
`tests/test_proof_map.py` keeps the map in step with the modules (#733).

### Stable formats and a stability policy for 1.x

[docs/stability.md](stability.md) states what 1.x keeps stable: the
formats a running pipeline reads, the contracts it proved, and the Python
API, which breaks in a minor release only loudly, with a test, a changelog
entry and a migration note
([#737](https://github.com/AlexanderNenninger/substrait-lean/issues/737)).

- The sink's contract record (`sverify.io.Contract`) has a `format`, 1, and
  a JSON schema, `sverify/schemas/sink-contract.schema.json`. A record
  without `format`, written before this release, reads as format 1; a
  record of a newer format is refused with an error that says to upgrade
  ([#734](https://github.com/AlexanderNenninger/substrait-lean/issues/734)).
- The Substrait contract metadata, `io.sverify.substrait.v1.Contract`,
  follows protobuf's rules for updating a message, and its manifest has a
  JSON schema, `sverify/schemas/substrait-manifest.schema.json`
  ([#735](https://github.com/AlexanderNenninger/substrait-lean/issues/735)).
- `python/tests/formats/` holds what each release wrote: Delta and Iceberg
  sinks from 0.4.0 on and Substrait exports.
  [`tests/test_formats.py`](../python/tests/test_formats.py) reads them all, and
  a pipeline resumes from an old Delta sink.

### The report as JSON

`Report.to_json()` writes a report as a versioned JSON document for CI jobs
and tools, and `Report.from_json()` reads it back into a `Report` with the
same verdict
([#736](https://github.com/AlexanderNenninger/substrait-lean/issues/736)).
The document holds the verdict, each postcondition with its reason, message
and counterexample, the runtime issues and assumptions, what the proof needs
(`Report.needs`), the facts, the non-NULL columns and the routes. Its format
is 1, with a JSON schema, `sverify/schemas/report.schema.json`, and follows
the rules of [docs/stability.md](stability.md): within 1.x it only gains
keys, and a reader refuses a newer format with an error that says to
upgrade. `python/tests/formats/` holds reports for
[`tests/test_formats.py`](../python/tests/test_formats.py) to read back.

### The `sverify` command

- `sverify check <file>[:<node>]` proves every contracted transform and node
  a Python file applies, without running it, and prints the contract in
  plain words first: what the output guarantees, what each refresh checks
  on the data, and what is not proved, each problem with a code. A dbt
  project goes to `sverify-dbt check`
  ([#744](https://github.com/AlexanderNenninger/substrait-lean/issues/744)).
- `sverify suggest <file> [--apply]` writes the preconditions the proofs
  need (`Report.needs`) into the decorators' `requires=`, then checks the
  file again.
- `sverify refresh <file>:<node>` runs a node and reports what changed;
  `sverify explain <code>` explains a code, and `sverify explain
  <file>:<node>` prints a node's full report.
- Every command takes `--json` (a provisional format until #736) and exits
  0 proved, 1 not proved, 2 refused, 3 budget exceeded, 4 error.
- `--timeout` (default 30 s, `SVERIFY_TIMEOUT`, 0 turns it off) bounds
  proof, planning and checking, never a refresh moving data.
  `--memory-limit` (`SVERIFY_MEMORY_LIMIT`) sets DuckDB's `memory_limit`,
  with a spill directory (`SVERIFY_SPILL_DIRECTORY`); a breach stops before
  any sink commits.
- `sverify.cli.discover(path)` does what `check` does from Python.

### Spark's local session keeps its parser cache bounded

`sverify.engines`' local Spark session turns on Spark's management of the SQL
parser's ANTLR cache (`spark.sql.parser.manageParserCaches`, flushed at 10 % of
the driver heap). The deeply nested SQL that sverify writes for date arithmetic
grew that cache to most of the 1 GB default heap, and later queries failed with
`AGGREGATE_OUT_OF_MEMORY` (the 0.5.0 Wheels run). `SVERIFY_MEMORY_LIMIT`
(#783) now also sets the session's `spark.driver.memory`.

## 0.5.0 (2026-11-05, tagged, not published)

### Breaking changes

Upgrading from 0.4.0, check these first. Each has its own entry below.

- `Report.run`, `Node.refresh` and a group's `refresh` refuse a plan whose
  report is not proved (#655). Pass `unverified=True` to run it anyway. Runs
  choose their route by default (`route="auto"`); `route=None` is gone.
- A precondition that sverify infers is an error by default (#655): add it to
  `requires`, or pass `on_inferred="warn"` (0.4.0's behaviour, with a
  warning) or `on_inferred="silent"`.
- Route classes are renamed (#655): `refines` is `exact`, and
  `refines_up_to` and `approx` are `observed`. The other two classes are
  `shim` and `refused`.
- A sink's `reproducible` defaults to doubles within the plan's proved bound
  (`floats="plan"`) (#655). A sink whose consumers need the same bits on a
  rerun states `reproducible=sv.equivalent()`.
- `Report.run` checks preconditions and the absence of new `±∞` on the data
  before it runs (#604, #575). A batch that breaks them is refused with a
  `PreconditionError`. `check_inputs=False` skips the precondition check.
- `AND` and `OR` evaluate both operands (#604, D19), so an error in either
  operand counts. A constant subexpression that raises makes the whole plan
  raise (#609). Both change the reference.
- Polars always runs on its streaming engine. Polars's engine settings and
  environment variables no longer choose the engine.
- The SQL lift refuses rankings with an `ORDER BY` of their own (#625).
- The reference leaves the order of ties open (#679, D24). Proofs hold for
  every order. A deterministic run (`deterministic=True`, an incremental
  refresh, or a sink's `reproducible=`) refuses a plan whose ties stay open,
  and names each place (`Report.tie_places`).
- `verify` checks a stated float tolerance against the plan's bound on each
  engine (#689). A tolerance tighter than every engine meets leaves the plan
  unproved; before, it was refused only at run time.

### `sv.rows_per` bounds the rows per key, and row caps bound exact sums

`sv.rows_per(["customer"], at_most=n)` in `requires` states that at most `n`
rows of an input agree on the columns. It is checked on the data like
`unique`. Lean carries the bounds through filters, sorts, `DISTINCT`,
projections, unions and joins on a key, and an aggregate grouping by the
columns has groups of at most `n` rows. So an integer or decimal `SUM` of
values in `[-m, m]` per group is proved to fit when `n · m` does, without a
cap on the whole table
([#219](https://github.com/AlexanderNenninger/substrait-lean/issues/219)).
`Report.relations` lists the bounds on each relation's rows.

A row cap (`sv.max_rows`) now also bounds the value of an exact `SUM`, so
decimal arithmetic on a sum, such as TPC-H q11's `SUM(…) * 0.0001`, can be
proved to fit
([#470](https://github.com/AlexanderNenninger/substrait-lean/issues/470)).

### Sharded integer AVG

`--shard` and `sverify.engines.run_sharded` split an integer `AVG` (Substrait's
`avg` of `i64` with an `i64` result) across shards: each shard computes a `SUM`
and a `COUNT`, the combining plan adds them up and divides, truncating toward
zero. Lean proves it once for algebraic aggregates, a final expression over
distributive partials (`Rel.eval_algebraic` in `SubstraitLean/Partition.lean`),
when the plan's column types make the argument an integer. `AVG` with a double
result is still refused with `float_order="exact"` ([#245](https://github.com/AlexanderNenninger/substrait-lean/issues/245)).

### COUNT, SUM and DISTINCT are maintained from changes

A node that ends in an aggregate of `COUNT` and integer `SUM` per group, or
in `DISTINCT`, is now maintained from the changes to its input when the
input has delta rules. It keeps a count and a sum per group beside its rows
and adds each batch's change to them, so a refresh no longer reads the input
of the groups a batch touches, and `status()` reports the node as
maintained. Lean proves the result equal to a full recompute, groups that
appear and disappear included (`LinearAgg.aggregate_maintained` and
`LinearAgg.distinct_maintained`). An integer `SUM` that leaves 64 bits still
raises, as on a full recompute. This is the first stage of
[#248](https://github.com/AlexanderNenninger/substrait-lean/issues/248).

### MIN, MAX, exact AVG, semi and anti joins are maintained from changes

A node that ends in `MIN`, `MAX`, or a `DECIMAL` `SUM` or `AVG` per group is
now maintained from its input's changes, like `COUNT` and integer `SUM`. A
batch that only inserts into a group merges its values into the group's
state; the groups it deletes from are recomputed from the new input, and
only those. A node that ends in a semi or anti join on equal keys keeps a
count of matches per key, so a refresh never reads the right side and reads
the left side only for the keys that gain their first match or lose their
last. Lean proves each equal to a full recompute
(`ExtremeAgg.extreme_maintained`, `ExtremeAgg.map_maintained`,
`SemiDelta.semi_maintained`), and the new state survives a failed commit.
`mean()` of integers, a double, is still recomputed by touched groups. This
is the second stage of
[#248](https://github.com/AlexanderNenninger/substrait-lean/issues/248).

### Polars runs decimal plans

`engine="polars"` runs plans over `DECIMAL` columns, which it used to refuse
("unsupported column type"). Values keep the plan's `DECIMAL(p, s)`, and the
translation computes what Polars rounds differently: a product at the sum of
the scales, a smaller scale and an `AVG` half away from zero, an empty `SUM`
as NULL ([#27](https://github.com/AlexanderNenninger/substrait-lean/issues/27),
[engine-profiles.md](engine-profiles.md#decimals-on-polars)). The 22
TPC-H queries, 8 TPC-DS queries and 10 finance queries of the catalogue now
run on Polars. A cast of a double to a decimal of more than 22 places is
refused there.

### `verify` reports a decimal `SUM` that may leave its precision

A `SUM` of decimals has a declared precision: ten more digits than its
argument, at most 38. DuckDB raises past it ("Overflow in SUM of DECIMAL"),
while `verify` let a contract over the sum be proved. It now reports the
overflow as it does an integer `SUM` that may leave 64 bits: with `infer`,
the sum is assumed to fit and checked on the data while the job runs
(`Report.assumed`), and row caps with a bound on the column prove it fits
([#316](https://github.com/AlexanderNenninger/substrait-lean/issues/316)).

### Black-box functions

DuckDB functions the checker treats as opaque now come from one table,
`core/Sverify/Core/BlackBox.lean` ([#325](https://github.com/AlexanderNenninger/substrait-lean/issues/325)).
Each row gives a function's types, how it treats NULL, whether it may raise,
and its laws, which the contract checker uses and Lean proves of the model.
The SQL lift reads them, the plan calls them under the URN
`extension:io.sverify:black_box`, and DuckDB runs its own function; other
engines refuse them (#271). The first two are `base64(encode(s))` (also
`to_base64`), never NULL for a string, and the aggregate `entropy(x)`, a
double at least 0, so `verify` proves `entropy(x) >= 0`. Adding a function is
adding a row ([reference semantics](portable-semantics.md#black-boxes)).

### Statistical aggregates as black boxes

The SQL lift reads more of DuckDB's aggregates as black boxes
([#326](https://github.com/AlexanderNenninger/substrait-lean/issues/326)):
`product`, `kahan_sum` (also `fsum`, `sumkahan`), `favg`, `sem` and `mad`, not
NULL over values, `sem` and `mad` at least 0; and `kurtosis`, `kurtosis_pop`
and `skewness`, which DuckDB raises on for infinite or huge values, so
`verify` reports a domain error. Black-box aggregates may now raise. Integers
are converted to doubles, as DuckDB converts them. `bit_count` of a BIGINT is
exact, in [0, 64]. `histogram` (a MAP) and `weighted_avg` (two arguments) are
refused with a reason. The engine facts `duckdb-moments` and
`duckdb-statistical-aggregates` record what DuckDB 2.0.0 does.

### Vector and list functions

The SQL lift reads DuckDB's vector functions of lists of doubles as black
boxes ([#327](https://github.com/AlexanderNenninger/substrait-lean/issues/327)):
`list_cosine_similarity`, at least -1, so `verify` proves
`array_cosine_similarity(a, b) >= -1`; `list_cosine_distance` and
`list_distance`, at least 0; `list_inner_product`,
`list_negative_inner_product` and `array_cross_product`. Each may raise, on a
NULL element or lists of different lengths. The `array_*` names are read as
the functions of lists. `list_sum` of integers is exact, a BIGINT as `SUM`'s.
`list_extract`, `list_element` and `array_extract` are read as `l[i]`, and
`array_value(…)` as a list literal. The engine facts `duckdb-list-vectors` and
`duckdb-list-sum` record what DuckDB 2.0.0 does.

### More DuckDB scalars as black boxes

The SQL lift reads more of DuckDB's scalars
([#328](https://github.com/AlexanderNenninger/substrait-lean/issues/328)),
as rows of the black-box table: `printf` and `format` of a format and one
value, which may raise; `octet_length(encode(s))` and `strlen(s)`, the UTF-8
byte length, at least 0; `signbit` of a double; and `yearweek` of a date,
bounded by DuckDB's dates. Lean evaluates all but `printf` and `format`.
`weekday(d)` is now read as `dayofweek(d)`, exactly. `age` stays refused:
its INTERVAL is not in the model. The engine facts `duckdb-printf`,
`duckdb-signbit` and `duckdb-yearweek` record what DuckDB 2.0.0 does
([reference semantics](portable-semantics.md#black-boxes)).

### A SUM of a double constant is a double SUM in the written SQL

The SQL writer read a double constant in an aggregate as an integer, as Lean's
`Expr.kind` does for a double's code, where Lean's parser goes by the plan's
literal. So `SUM('inf'::DOUBLE)` was written as an integer `SUM` and raised
"integer overflow in SUM: inf", where `Rel.eval` and DuckDB give `inf`. The
writer now reads the declared type as Lean does (`doubleJ`), for `SUM`, `AVG`
and the sides of `COVAR_*` and `CORR`
([#341](https://github.com/AlexanderNenninger/substrait-lean/issues/341)).

### Hash joins and hash aggregation in Lean's evaluator

`substrait-check` evaluates plans with inlined data through `Rel.evalFast`
(`SubstraitLean/EvalFast.lean`), which Lean proves equal to `Rel.eval`, rows and
order included (`Rel.evalFast_eq`). Equi-joins, semi-joins, `EXCEPT` and `INTERSECT` hash the right
side, and `DISTINCT`, `fn(DISTINCT …)` and `GROUP BY` use hash sets and maps,
where `Rel.eval` compares every pair of rows. The query of DuckDB's
`hash_join_dict_surviving_outer_build.test` (3,532 rows) evaluates in 0.41 s,
down from 9.2 s, and its larger variant in 0.33 s, down from 54 s.
`substrait-check --eval-spec` evaluates with `Rel.eval`, for tests
([#357](https://github.com/AlexanderNenninger/substrait-lean/issues/357)).

### Proved error bounds for sharded double `SUM` and `AVG`

`--shard` and `sverify.engines.run_sharded` with `float_order="any"` now split
`SUM` and `AVG` of doubles with a proved bound on how far each result is from
Lean's one-pass sum. Each shard also reports `SUM(|x|)`, `COUNT(x)` and
`MAX(|x|)` per split double, `--shard`'s output says which columns carry the
bound (`float_bounds`, `Split.float_bounds`), and `run_sharded(...,
tolerance=True)` returns a `Sharded` with τ per row and column.
`sverify.partition.apriori_tolerance` gives the bound before running, from a
row cap and a bound on the values. The bounds are proved in
`float-bounds/FloatBounds/Shard.lean` and linked to the split plan by
`floatSplit_sum` and `floatSplit_avg` in `SubstraitLean/Partition.lean`
([#428](https://github.com/AlexanderNenninger/substrait-lean/issues/428)).

### The SQL lift reads the variance family

`sv.sql` and SQL transformations now lift `STDDEV_SAMP`, `STDDEV_POP`,
`VAR_SAMP`, `VAR_POP`, the aliases `STDDEV` and `VARIANCE`, `COVAR_SAMP`,
`COVAR_POP` and `CORR`, of integers and doubles, to the Substrait functions the
Ibis producer writes. With `semantics="duckdb"`, `CORR` is DuckDB's: NaN for
one pair or a side whose values are all equal, where the reference's is NULL
(`duckdb-corr`). The SQL writer now runs a `FILTER` on `COVAR_*` and `CORR`. Sverify proves what it proves for Ibis's `std()`, so
`SELECT workflow, stddev_samp(duration_s) FROM jobs GROUP BY workflow` gives
"a double ≥ 0.0 or NULL", with `GROUP BY ROLLUP` too. Of a `DECIMAL` they are
refused for now
([#433](https://github.com/AlexanderNenninger/substrait-lean/issues/433)).

### `verify` proves that a `SUM` of a 0/1 flag fits 64 bits

Counting rows with `SUM(CASE WHEN … THEN 1 ELSE 0 END)` no longer gets a
"SUM overflow" warning. A group has fewer than 2⁶³ rows, as `COUNT(*)` is a
BIGINT in the reference and in every engine, so a `SUM` of values in
`[-1, 1]` fits 64 bits without a row cap. The size hypothesis of the
reference semantics now states that bound. Values in a wider range still
need `sv.max_rows(n)` to be proved
([#437](https://github.com/AlexanderNenninger/substrait-lean/issues/437)).

### Ibis conditions on SQL transformations

`sv.verify` on a SQL string took only SQL conditions and raised a
`TypeError` on an Ibis one. Its `ensures` and `requires` now take Ibis
conditions too: an Ibis postcondition reads the lifted query's output, and
an Ibis precondition its input table, so a query keeps its contract when it
moves between SQL and Ibis
([#438](https://github.com/AlexanderNenninger/substrait-lean/issues/438)).

### DeltaSink accepts its constraints as Delta stores them

Delta (delta-rs) reads a CHECK constraint back in its own form: `x BETWEEN 0 AND 10` as `x >= 0 AND x <= 10`, and `hi >= lo` as `lo <= hi`. `DeltaSink` now compares constraints after rewriting `BETWEEN` into its two comparisons and turning every comparison to face the same way, so a stored node with a proved `between` or a column-to-column comparison in its `ensures` refreshes again after its first write ([#439](https://github.com/AlexanderNenninger/substrait-lean/issues/439), [#487](https://github.com/AlexanderNenninger/substrait-lean/issues/487)).

### The options a plan meets, and whether its proof transfers

`substrait-check --dependencies <plan.json>` lists the options a plan meets,
with the reference's, DuckDB's and Polars's choice at each. It says, for each
pair of profiles, whether a proof under the first holds under the second, and
which shims each engine needs for the plan. Lean proves the check sound
(`Rel.transfer_of_transferB`,
[#444](https://github.com/AlexanderNenninger/substrait-lean/issues/444)).

### Engine settings checked before a routed run (#444)

A profile's facts hold under the engine's default settings. Before
`Report.run(..., route=...)` or `refresh(route=...)` runs, sverify reads
the settings the plan will run under and compares them with those the
facts were probed under. A setting a choice depends on refuses the run
with the setting named (`sverify.errors.EngineSettingsError`): on DuckDB
`default_null_order`, `default_order`, `integer_division`,
`error_on_division_by_zero`, `ieee_floating_point_ops`,
`default_collation`, `scalar_subquery_error_on_multiple_rows`,
`enable_optimizer` and `disabled_optimizers`; on Polars an engine
affinity that forces another engine than streaming
(`pl.Config.set_engine_affinity("in-memory")`), since sverify runs
Polars's streaming engine (#605). DuckDB's
`preserve_insertion_order` warns (`EngineSettingsWarning`). `TimeZone` and
`Calendar` are not checked: the written SQL never reads them
(duckdb-time-zones). DuckDB's settings are read on the cursor sverify
runs plans on, so a `SET GLOBAL`, or a `SET` of a global-only setting, is
seen; a session's `SET` on another cursor is not.

### DuckDB and Polars as choice tables

`substrait-check --options` now prints DuckDB's (2.0.0) and Polars's (2.1.0)
choices and how each relates to the reference, option by option, for integer
and double arithmetic, `SUM`, `AVG` and sorts, from their facts in
`characterization/`
([#444](https://github.com/AlexanderNenninger/substrait-lean/issues/444)).
A plan's integer `divide` may now state `division_type: TRUNCATE`, which is
what it computes.

### The float tolerance per engine

`--contract` now gives each double output column a bound per engine
(`"epsilon_by_engine"`). The bound carries the summation order's share and
each engine's own per-operation error through `+ − × /` from the ranges the
preconditions give: Polars's division by a literal is within 3u of IEEE's
quotient, and its `log10`, `log2` and `log(b)` within 2.1 ulp; DuckDB's
`log(b, x)` within 1.4 ulp; `+ − × /` and `sqrt` are correctly rounded on
both. Lean does not prove these bounds yet
([#444](https://github.com/AlexanderNenninger/substrait-lean/issues/444)).

### Engine sums, transfers up to an order, and a LIMIT over ties

- DuckDB's and Polars's double `SUM` and `AVG` are within #85's bound of the
  reference's, not one of its orders: DuckDB merges partial sums in finishing
  order and adds a constant vector as one product; Polars's in-memory groups
  use Kahan's sum
  ([#633](https://github.com/AlexanderNenninger/substrait-lean/issues/633)).
- The transfer check between profiles (`--transfer`, a route's transfer)
  accepts a behaviour below the one the proof used, such as a sequential sum
  where the proof allowed any order.
- A contract's dependency report leaves out the value choices of columns
  nothing reads.
- A `LIMIT` below an `ORDER BY` that ties, or with none, makes the report
  not deterministic
  ([#444](https://github.com/AlexanderNenninger/substrait-lean/issues/444), D10).

### The reference's options in one table

The options a plan may set, and the reference's choice at each, are now one
table in Lean (`core/Sverify/Core/Options.lean`, step 1a of
[#444](https://github.com/AlexanderNenninger/substrait-lean/issues/444)), and
the parser reads it. `substrait-check --options` prints it. Plans are read as
before, with one addition: `variance` and `std_dev` of integers accept
`rounding: TIE_TO_EVEN`, as `avg` of integers does.

### Polars plans stream, with native expressions

The Polars engine now computes integer `POWER`, month arithmetic and
`date_trunc` of dates, `GREATEST` and `LEAST`, double sort, group and join
keys, and the aggregates `COUNT`, `MIN`, `MAX`, `BIT_AND`, `BIT_OR`,
`BIT_XOR`, `VARIANCE`, `STDDEV` and their `DISTINCT` forms as Polars
expressions, where it ran Python and numpy on each batch before, so these
plans run fully on Polars's streaming engine. A test checks every plan the
Polars tests run: a node on the in-memory engine fails it unless
`polars_engine.ALLOWED_FALLBACKS` lists it (`ARRAY_AGG`'s ordered list,
window frames). `Report.run(..., streaming="require")` refuses a plan with
such a node, and a routed run records them in `Route.fallbacks`.

Double `/` is Polars's own: by a constant it goes through the reciprocal and
is within 2 ulps (PL-3, from #608), and a subnormal divisor is refused on the
data. numpy, imported only when needed, keeps `%` of doubles (C's `fmod`)
and `ROUND(x, d)`'s division by `10^d` exact. `power(-inf, 0.5)` is `+inf`
and a difference of zeros the one zero, where Polars gives NaN and `-0.0`
([#444](https://github.com/AlexanderNenninger/substrait-lean/issues/444)).

### Plans checked under Polars's semantics run natively on Polars

`verify(semantics="polars")` now checks an Ibis transformation under
`Profile.polars`, an evaluable profile in Lean
(`SubstraitLean/PolarsProfile.lean`): integer `//` and `%` floor, as Polars's
do, so a postcondition such as `x % 2 >= 0` is proved. The plan states
`division_type: FLOOR`, the checker reads it as Polars's remainder (proved on
64-bit integers), and `report.run(con, "polars", route="auto")` takes the
`native` route, with no shim. DuckDB and the other engines refuse such a plan
with the reason. `substrait-check --contract` answers `"profile": "polars"`,
so the re-check route can target Polars, and inferred preconditions work
under `semantics="polars"`
([#444](https://github.com/AlexanderNenninger/substrait-lean/issues/444)).

### The Polars shims, proved (#444)

Each shim and guard of the translation from the portable profile to Polars
(`sverify._polars_shims`) now has a Lean theorem of its name,
`Polars.<name>` in `SubstraitLean/PolarsShims.lean`: the shimmed expression
gives the reference's value, and each guard flags exactly where the
reference's precondition fails. `Polars.written_faithful` and
`Rel.polars_sound` prove the error-side rows need no shim for a verified
plan. `substrait-check --options` reports these rows as `"evidence":
"proved"` with the theorem and the facts its model rests on.

### Polars runs the reference natively, with named shims

The Polars engine now runs integer `+`, `-`, `*`, division and remainder, and
`SUM` and `AVG` of a group as Polars's own operations. Where Polars 2.1.0
gives another value than the reference on inputs the reference does not raise
on, a named shim (`sverify._polars_shims.SHIMS`) gives the reference's:
truncating division and remainder, `ROUND`'s halves away from zero, `NULL` for
an empty `SUM`, the integer `AVG` in its declared type, one zero, each sort
key's NULL placement and stable ties. Each shim names the Polars fact it rests
on ([#444](https://github.com/AlexanderNenninger/substrait-lean/issues/444)).

A double `SUM` or `AVG` now adds in Polars's own order, which the reference
allows (`sum_order = ANY`), so its last bits may differ from `Rel.eval`'s. A
sort key without a direction sorts ascending with NULLs last. `guards=` of
`run` and `to_lazy` also takes the issues to check by name, such as
`{"SUM overflow", "overflow to infinity"}` for the preconditions a report
assumes ([#575](https://github.com/AlexanderNenninger/substrait-lean/issues/575)).

### Polars runs every query on the streaming engine

Sverify now runs each Polars query on Polars's streaming engine, named
explicitly, so `POLARS_ENGINE_AFFINITY`, `pl.Config.set_engine_affinity`,
`POLARS_FORCE_STREAMING` and `POLARS_AUTO_STREAMING` no longer choose the
engine. A Polars `LazyFrame` given as a source is collected the same way.
Operators the streaming engine lacks still run on the in-memory engine inside
the streaming plan; `sverify.polars_engine.streaming_fallbacks` lists them
for a query
([#444](https://github.com/AlexanderNenninger/substrait-lean/issues/444)).

### Proved float tolerances for `SUM` and `AVG`

The per-plan tolerance `--contract` reports for a double `SUM` or `AVG`
(`"epsilon"`) is now proved in Lean for every summation order the engines
use: trees of additions, DuckDB's constant runs and Polars's Kahan sum
([#444](https://github.com/AlexanderNenninger/substrait-lean/issues/444),
[#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85)). So is
the relative bound for values of one sign, and the propagation of `ε` through
`+`, `-`, `*` and `/` per engine
([#568](https://github.com/AlexanderNenninger/substrait-lean/issues/568)).
Routes that rest on these bounds report evidence `proved` where they reported
`tested`; elementary functions and `Float32` sums stay `tested`
([docs/float-bounds.md](float-bounds.md#the-engines-orders-and-epsilon-444)).

### The realizability table (#444)

`docs/realizability.md` lists, for DuckDB and Polars and every option of
the catalogue, how a plan verified under the reference runs there: native,
after a shim (with its cost), up to an observation, within a float bound,
behind a precondition the reference raises on, or refused, with the theorem
or facts each row rests on, and the shim count per engine. It is generated
from `substrait-check --realizability` (`SubstraitLean/Obligations.lean`)
by `python -m sverify_dev.realizability --write`, and
`tests/test_realizability.py` checks it is current. `Rel.duckdb_refines`
states DuckDB's translation as a refinement of the reference, raise sets
included (`Lowering.lowerRel_raises`). `substrait-check --dependencies` and the
route's class list the Polars `null_order` shim only where a key leaves its
NULL placement unspecified.

### Routes and determinism in refreshes (#444)

- `Node.refresh(engine=..., route="auto")` and `sv.group(...).refresh(route=...)`
  take each node's proof to the engine by a route, as `Report.run` does,
  and refuse before anything runs where none applies
  (`sverify.errors.RouteError`). `StageRefresh.route` records the route and
  its class.
- A stored node whose result is not determined up to row order (its
  report's `deterministic`) is refused: its sink commits each epoch once,
  so a rerun must give the same rows (D10 of
  [core-semantics.md](decisions.md#d10-determinism)). A node
  without a sink reports it.

### What a rerun must reproduce (#444, D20)

Each output now has two observations: the postcondition's
(`sv.equivalent` in `ensures`), and what a rerun must reproduce, which
the result's consumer states. Sinks take `reproducible=sv.equivalent(...)`
(`DeltaSink`, `IcebergSink` and custom sinks through `Sink.__init__`), with
rows as a multiset and exact values by default, since a sink commits each
epoch once. `refresh(reproducible=...)` and
`Report.run(..., route=..., reproducible=...)` state one for a run; a plain
run requires none and reports determinism. The engine's run-to-run
variation on the options the plan depends on (the `rerun` column of its
choices; for Polars's streaming float `SUM`, within the plan's bound) must
refine it, and a result not determined up to row order fails every
requirement. Otherwise the refresh or run is refused with the reason
(`RouteError`). `deterministic=True` asks for exact values. Where the
tables have no `rerun` for an option, it is read as exact and the route
reports `rerun_evidence="tested"`.

### Observations in postconditions, and routes to engines (#444)

- `sv.equivalent(rows=…, floats=sv.within(abs=…, rel=…, ulps=…), zeros=…, timestamps=…, strings=…, decimals=…, errors=…)`
  in `ensures` names what the result's consumer observes: rows as a multiset
  (the default) or a sequence, doubles exact or within a tolerance, one zero
  and one NaN, timestamps to a precision, strings up to NFC. Observations are
  ordered by refinement, component by component (`Observation.refines`), and
  `Observation.equal` compares two results up to one. Each other postcondition
  that depends on what the observation ignores says so
  (`CheckedCondition.ignores`), and the report is then not proved.
  Without `equivalent`, nothing changes.
- `Report.run(con, engine, route="auto")` chooses how the proof reaches the
  engine: natively where the plan was verified under the engine's profile,
  through the reference's translation, by the option-wise transfer check,
  or by a re-check under the engine's profile, and refuses the plan with the
  reason otherwise (`sverify.routes`, decision D13 of
  [core-semantics.md](core-semantics.md)). The route goes into
  `Report.routes`; `route="native"` and the others take that route or refuse.
  `deterministic=True` refuses a plan whose result is not determined up to
  row order (D10). Each route carries the plan's class on the engine
  (`Route.cls`: refines, refines up to an observation, approx, shim or
  refused), and an engine that agrees with the reference only up to an
  observation the postcondition does not state is refused, or shimmed. A
  function the engine does not run refuses the plan with the reason. Before
  it runs, a routed run checks the preconditions, the inferred bounds and
  the assumed `SUM`s on the data (`Report.check_inputs`) and refuses a
  batch that breaks one, naming it (`PreconditionError`). Without `route`,
  `run` behaves as before.
- `semantics="polars"` checks an Ibis transformation under Polars's
  profile, once the checker has one.
- `sv.equivalent(elements="multiset")` ignores the order of a list's
  elements. A postcondition the checker does not prove, and that reads the
  value of `first` or `last` without an order or a list's element order,
  says it depends on that open choice.
- Engine profiles record the versions their facts were probed at (DuckDB
  2.0.0, Polars 2.1.0). A routed run on another version warns
  (`EngineVersionWarning`), and one on another major version is refused
  (`EngineVersionError`) until the probes are re-run (D14).

### Unspecified and clustered sort directions

A `SortRel` key may now leave its direction unspecified, read as ascending
with NULLs last, or be `SORT_DIRECTION_CLUSTERED`, any order with equal keys
adjacent; both were refused before. A window's or a measure's order still
states its direction. Lean's `Rel.AllowedP` states what each profile allows,
with `Rel.allowed_core` proving the reference within the core
([#444](https://github.com/AlexanderNenninger/substrait-lean/issues/444),
`docs/core-semantics.md`, D6 and D8).

### Checking under Substrait's own semantics

`verify(semantics="substrait")` checks an Ibis transformation under
`Profile.substrait`, Substrait's semantics as its extension YAMLs state it
([#444](https://github.com/AlexanderNenninger/substrait-lean/issues/444)):
each option at the plan's preference among the YAML's values, any of them
where the plan states none, two zeros and signed NaNs as IEEE 754 has them,
and open wherever the YAMLs say nothing. Lean proves it refines the core
(`Profile.substrait_le_core`). The reference's proof holds there when, at
every option the plan meets, Substrait allows nothing the reference does
not; otherwise `Report.transfer` names the options. `substrait-check
--profile-diff` lists where the two profiles differ, published in
[docs/core-semantics.md](core-semantics.md#the-substrait-profile).

### Substrait's own test cases run against `Profile.substrait`

The function test cases of `substrait-io/substrait` v0.106.0 run against
Substrait's profile on every pull request ([#444](https://github.com/AlexanderNenninger/substrait-lean/issues/444), step 4):
`python -m sverify_dev.substrait_cases`, with the ledger
`upstream/substrait-cases.json`. Of 1,317 cases, 631 agree, 625 are refused
and 61 disagree, each disagreement a wrong test case
([ST-13](https://github.com/AlexanderNenninger/substrait-lean/blob/main/upstream/bugs/ST-13.json), [ST-14](https://github.com/AlexanderNenninger/substrait-lean/blob/main/upstream/bugs/ST-14.json),
[ST-15](https://github.com/AlexanderNenninger/substrait-lean/blob/main/upstream/bugs/ST-15.json)).

The replay fixed four parser bugs. `negate` of an integer constant at the
least value of its type (`negate(-128::i8)`) now overflows by its `overflow`
option, where it folded to 128. A call with a list literal argument
(`cardinality([1, 2, 3])`) is read, where constant folding refused it.
`variance` and `std_dev` read their `distribution` as the leading enum
argument of their current signatures. A date minus an interval whose result
is typed as a timestamp of any precision is refused, as the date plus one is,
where it returned a date.

### Delta tables with dots in their names, and `uc://` sinks

A `DeltaSource` or `DeltaSink` whose path ends in a name with dots
(`.../homelab.metrics.orders`, or `uc://homelab.metrics.host_minute`) got a
default name with dots, which the DuckDB engine read as catalog.schema.table,
so the first refresh failed
([#451](https://github.com/AlexanderNenninger/substrait-lean/issues/451)).
The default name now replaces the dots with underscores
(`homelab_metrics_orders`), and for `uc://catalog.schema.table` it is the
table's name (`host_minute`).

`DeltaSink("uc://…")` no longer hangs in delta-rs 1.6.6's
`DeltaTable.is_deltatable`: it opens the table, and raises a `ValueError`
saying to register the table first when Unity Catalog doesn't have it, since
a sink can't create a table through the catalog. The `DeltaSource` docs note
that delta-rs takes the `unity_*` options in lowercase and that a MinIO
endpoint goes in the same options as the catalog's.

### A local `DeltaSink`'s commits log what they changed

A `DeltaSink` on a local path commits the files DuckDB wrote, and the Delta
history showed that commit as a `WRITE` with no `operationMetrics`, while
the same refresh on S3, a delta-rs MERGE, logged the rows it inserted and
deleted ([#453](https://github.com/AlexanderNenninger/substrait-lean/issues/453)).
The local commit now logs a write's metrics (`num_added_rows`,
`num_added_files`, `num_removed_files`, …) and, for a change, the ones
delta-rs's MERGE logs (`num_target_rows_inserted`,
`num_target_rows_deleted`, `num_target_rows_copied`,
`num_target_files_added`, …), with `operationParameters.sverify` set to
`merge` or `created`. The operation stays `WRITE`: delta-rs 1.6.6 refuses
another name.

### Touched frames are proved

Lean now proves the touched-frames strategy, which maintains window
aggregates over bounded RANGE frames of one time column by recomputing only
the rows near a batch's changes
([#458](https://github.com/AlexanderNenninger/substrait-lean/issues/458),
part of [#294](https://github.com/AlexanderNenninger/substrait-lean/issues/294)).
A window row depends only on the rows of its partition whose time lies in
its frame (`TouchedFrames.outRow_local`), so the rows outside
`[t0 - end, t1 - start]` keep their values and the rows inside come out the
same from the narrowed input (`TouchedFrames.framed_batch`). `status()` and
the refresh summary no longer say "tested, not proved", and
`NodeStatus.tested` is now `NodeStatus.framed`.

A window whose frames all end before the row (or start after it) lost the
output rows near the end of a batch's span: the recompute read too few
input rows. The span now always holds the row itself.

### A verify report runs the plan it checked

`Report.run(con, engine=None)` runs the plan a `sv.verify` report is about,
for an Ibis expression or a SQL query, with its `params` and `semantics`.
Running that plan used to take `sverify.contracts.plan_json`, outside the
public API. `Report.plan` holds the plan as Substrait JSON
([#461](https://github.com/AlexanderNenninger/substrait-lean/issues/461)).

### An Iceberg sink maintains its table

A streaming `IcebergSink` used to add a snapshot, a data file and a position
delete file on every refresh, so a two-row aggregate refreshed every minute
grew by some 1,440 snapshots and 2,900 files a day. `IcebergSink` now takes
`DeltaSink`'s maintenance options: `compact_every=N` compacts the table after
every N writes, rewriting the data files with position deletes and the small
files of each partition as data files of their live rows in one `replace`
snapshot, and dropping the delete files no data file reads.
`snapshot_retention=` then expires older snapshots (keeping `min_snapshots`
and the sink's own last one) and deletes the files only they referenced.
`maintain()` runs it on demand. The compaction snapshot carries the contract,
so a restarted job resumes past it, and downstream nodes read through it. With
`compact_every=4`, an aggregate refreshed 37 times holds at most 5 snapshots,
4 data files, 3 delete files and 41 files on disk, and equals a full
recompute throughout (`test_maintenance_keeps_a_streaming_sink_bounded`)
([#465](https://github.com/AlexanderNenninger/substrait-lean/issues/465)).

### A partitioned Iceberg sink takes only the change

An `IcebergSink` whose table is partitioned (identity, `day()` or any other
transform) writes each refresh as one snapshot of position deletes and new
rows in the partitions the change touches, as an unpartitioned table
already did ([#43](https://github.com/AlexanderNenninger/substrait-lean/issues/43)).
It used to overwrite the whole table in two snapshots on every refresh. The
deletes read only the data files of the partitions the deleted rows fall
in, each delete file is in the partition of its data file, and the other
partitions keep their files. Rows are split by partition without
`pyiceberg-core`, which pyiceberg 0.12 needs for every transform but
`identity`, so a `day()`-partitioned sink also works without it
([#466](https://github.com/AlexanderNenninger/substrait-lean/issues/466)).

### An Iceberg sink creates its table where and how you say

`IcebergSink` takes `location=`, `partition_by=` and `properties=`, and its
first write creates the table with them in one commit. A catalog without a
default location, such as Unity Catalog's Iceberg REST catalog on a schema
without a managed storage root, can now hold a sink, and a sink can create a
partitioned table itself (`partition_by=[("ts", "day"), ("host",
"identity")]`), which then takes each change in the partitions it touches
([#466](https://github.com/AlexanderNenninger/substrait-lean/issues/466)).
They apply only to a table the sink creates: a sink on an existing table
that differs from them warns once and leaves the table as it is
([#468](https://github.com/AlexanderNenninger/substrait-lean/issues/468)).

### Upstream bugs as JSON documents

The upstream bugs ledger is now one JSON document per bug,
`upstream/bugs/<id>.json`, in the format of `upstream/bug.schema.json`, and
the lift's backlog of tests is `python/tests/lift_backlog.json`, with a
reason for each test. `python -m sverify_dev.bugs` and `tests/test_bugs.py`
check both: the schema, unique ids that name their files, and that the files,
engine facts and tests they link to exist (#477).

### Checks on data no longer warn through pandas

The checks on data (`on_unproved="runtime"`, `requires` on bound tables, node
refreshes) counted violations with Ibis's `execute()`, which converts the count
through pandas. Under Ibis 12 and pandas 3.1 that printed a `Pandas4Warning`
about `future.infer_string`, in notebooks 4 and 5 of the tour among other
places. The counts are now fetched through Arrow
([#479](https://github.com/AlexanderNenninger/substrait-lean/issues/479)).

### A report's assumed SUM names its column

`Report.assumed` named an integer `SUM` it assumes fits 64 bits by Lean's
column index (`SUM of $2`), while the hint on the same report named the
column. The assumed line now names the column the `SUM` adds up, as the hint
does (`SUM of amount_cents`), and `Issue.column` holds it
([#480](https://github.com/AlexanderNenninger/substrait-lean/issues/480)). A
report on SQL text, and a `SUM` of an expression, keep Lean's notation.

### The installed wheel's tests skip the refusal-message scan

`test_refusal_messages.py` reads the repository's sources, which the Wheels
workflow's copy of the tests against the installed wheel doesn't have. It now
skips there, as `test_scripts.py` does, so the wheel builds pass again
([#483](https://github.com/AlexanderNenninger/substrait-lean/pull/483)).

### A sink recovers from a write that failed after its commit

A `DeltaSink` write that raised after its commit had landed, for example
reading the table's version back while the object store restarted, left
every later refresh of the node failing in the same process until a restart
([#488](https://github.com/AlexanderNenninger/substrait-lean/issues/488)).
The next refresh now finds the epoch the table committed in its transaction
version and writes on from that state, as a restarted job does. A write that
failed before its commit is replayed. This holds for every sink with a
`committed()` that reads the sink back.

### Rolling means, MIN over a sliding frame, window aggregates of expressions

Sverify verifies `AVG`, a `SUM` of doubles and `MIN` over a frame that does not
start at UNBOUNDED PRECEDING: rolling means over rows or over an interval, and
`MIN` over a sliding frame. DuckDB and Polars run them; DataFusion, which
slides a frame by retracting rows, still refuses them. A window aggregate's
argument may be an expression (`(t.qty * 2).sum().over(group_by="name")`): the
checker computes it in a projection under the window, so its overflow and
other issues are checked as a projection's
([#506](https://github.com/AlexanderNenninger/substrait-lean/issues/506)).

### A time of day plus an interval, and truncated

`t.ts.time() + ibis.interval(hours=1)` and `t.ts.time().truncate("h")` now
verify, and run on DuckDB. A time of day plus a constant interval wraps around
midnight both ways, as DuckDB computes it (`TIME '23:30' + INTERVAL 1 HOUR` is
`00:30`); an interval with months is refused. Truncation to an hour, minute,
second or millisecond is a floor of the microseconds. The SQL lift reads
DuckDB's `TIME ± INTERVAL` too. Other engines refuse both until #271
([#507](https://github.com/AlexanderNenninger/substrait-lean/issues/507)).

### typeof of a column is a constant

`t.qty.typeof()` now verifies: the Ibis producer folds `typeof` of a column to
DuckDB's name of its type (`BIGINT`, `DECIMAL(10,2)`, `VARCHAR[]`), a string
constant in the plan, so every engine gives the same name. `typeof` of an expression, a struct or a map is refused,
since the engine infers that type its own way
([#508](https://github.com/AlexanderNenninger/substrait-lean/issues/508)).

### `uc://` sinks tell a registered table without a Delta log apart

`DeltaSink("uc://…")` on a table Unity Catalog has registered, but whose
storage location has no `_delta_log/` yet, said the table was missing from
the catalog and to register it, which it already was
([#512](https://github.com/AlexanderNenninger/substrait-lean/issues/512)).
The sink now says the location has no Delta table yet, with delta-rs's
reason, and that the first version must be written there (for example with
`write_deltalake` and the catalog's READ_WRITE keys). The catalog's
`TABLE_NOT_FOUND` and `SCHEMA_NOT_FOUND` keep the message to register the
table.

### A refresh that fails while committing changes nothing

A refresh that failed after DuckDB had updated a view's state in place (an
out-of-memory error, say) left the view ahead of its recorded source
versions, and the retry in the same process applied the batch a second
time: duplicated rows, then `changes delete rows that are not in the
inputs` or delta-rs's `rows failed validation check` in a sink. The commit
now updates the Python side first and DuckDB's state last, in one
transaction, and restores the old tables, versions and states on any
failure, so the retry applies the batch once
([#515](https://github.com/AlexanderNenninger/substrait-lean/issues/515)).

### A Delta source dropped and created again rewrites its sinks

A Delta source dropped and created again at the same path starts its
versions over. Its sinks had committed a higher epoch, so each refresh
skipped the write as "already committed" and kept the old table's rows,
with no error, in the same process and after a restart
([#516](https://github.com/AlexanderNenninger/substrait-lean/issues/516)).

The contract now records each Delta source's table id (`metaData.id`,
`Contract.table_ids`). When a source's id changed, or its version went
down, the sink's rows come from another table: the refresh recomputes the
node and overwrites the sink, so it holds a full recompute of the new
table. `DeltaSource.changes` reads the new table's snapshot when the table
was created again since the version asked for (the report says
"created again"), and a restarted job doesn't resume from a state stored
from the old table.

### Two processes refreshing the same `DeltaSink` no longer write a change twice

`DeltaSink` read the epoch the table had committed, then loaded the table
again and committed, so a commit by another process in between went
unnoticed. Two pods of one job during a rolling deploy, or a cron run
overlapping a slow one, could both write the same change, or write an older
change on top of a newer state, and later refreshes kept the duplicate rows
([#517](https://github.com/AlexanderNenninger/substrait-lean/issues/517)).

The commit is now conditional. It is made on a snapshot whose transaction
version (`app_id`) is still the one the refresh read, and every commit that
changes rows carries the transaction, so delta-rs's conflict check rejects a
concurrent one. The process that loses raises
`sverify.errors.ConcurrentWriteError`, naming the sink, and its write is not
committed. Its next refresh skips the state the other process committed, or
writes the whole table. This holds for local (native) commits and for
MERGE. A sink of your own raises the same error to get the same recovery.

### Exact median, quantiles, mode and arg_min/arg_max

Sverify now verifies the exact quantiles, the mode and `arg_min`/`arg_max`
([#53](https://github.com/AlexanderNenninger/substrait-lean/issues/53)), from
Ibis (`median()`, `quantile(q)`, `mode()`, `argmin()`, `argmax()`) and from
DuckDB's SQL (`median`, `quantile_cont`, `quantile_disc`, `quantile`,
`mode(x ORDER BY …)`, `arg_min`, `arg_max`), and runs them on DuckDB:

- `quantile_disc(x, q)` is the value at position `⌈n·q⌉` of the values in
  order; `quantile_cont(x, q)` and `median(x)` interpolate between the two
  neighbours at `(n−1)·q`, of doubles or of integers converted. `q` is an
  exact decimal in `[0, 1]`. Contracts know a median or quantile lies within
  its column's range.
- `mode` breaks ties by its own `ORDER BY`, and is refused without one;
  Ibis's `mode()` takes the smallest of the most frequent values.
- `arg_min(x, y)` is `x` at the row with the smallest `y`, over the rows where
  neither is NULL; ties are the engine's choice unless a key settles them, as
  for `first()`.

What DuckDB 2.0.0 does with each is recorded as engine facts
(`duckdb-quantile-disc`, `duckdb-quantile-cont-interpolation`,
`duckdb-mode-ties`, `duckdb-arg-min-nulls`). Other engines refuse them until
[#271](https://github.com/AlexanderNenninger/substrait-lean/issues/271), and
approximate quantiles stay refused
([#469](https://github.com/AlexanderNenninger/substrait-lean/issues/469)).
H2O's groupby q6 and the catalogue's median and arg_max queries now verify.

### A recreated Iceberg source no longer leaves its sinks stale

An Iceberg table dropped and created again under the same identifier is
another table, even where its sequence numbers reach the old ones. An
`IcebergSource` now records the table's UUID with each version it reads,
and sinks record it in their contract (`Contract.table_ids`), as Delta
sources do with their table id since
[#516](https://github.com/AlexanderNenninger/substrait-lean/issues/516). A
refresh then reads the new table in full, and a restarted job recomputes
its nodes instead of resuming from rows of the old table
([#533](https://github.com/AlexanderNenninger/substrait-lean/issues/533)).

### Two writers of one `IcebergSink` no longer apply a change twice

An `IcebergSink` now commits only while the table still holds the epoch it
read, as a `DeltaSink` does since
[#517](https://github.com/AlexanderNenninger/substrait-lean/issues/517). When
two processes refresh the same sink, the one that commits second raises
`ConcurrentWriteError`, also where pyiceberg would retry its commit on top
of the other writer's snapshot, and where both create the table. Its next
refresh writes the whole table, or skips the state the other writer
committed
([#534](https://github.com/AlexanderNenninger/substrait-lean/issues/534)).

### Window variance, unordered STRING_AGG, signed Ibis frame offsets, divisor suggestions

`VARIANCE` and `STDDEV` (of a sample or a population) now verify over a
window ([#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54)).
Over a frame they are the reference's own two passes, which DuckDB runs
exactly; other engines refuse them for now (#271).

`group_concat()` / `STRING_AGG` without an order verifies: the strings may come
in any order, so `verify` reports the plan as not deterministic and proves no
postcondition about it. DuckDB joins them in the input's order.

Ibis windows with a negative offset count the other way, as Ibis means them:
`following=-1` is `1 PRECEDING`. Ibis's own SQL writes `-1 FOLLOWING`, which
DuckDB refuses ([IB-4](upstream/bugs/IB-4.json)).

`verify` now proposes a precondition for a division by an aggregate: each value
at least 1 (or 0.01 for a decimal) for a `SUM`, and the column NOT NULL for a
grouped `COUNT` (`_.size >= 1`, `_.user_id.notnull()`).

### Polars refuses `regexp_match` patterns with flags or lookarounds

The Polars engine counted the entries of `regexp_match` by asking Polars, so it
ran patterns with `(?i)`, named groups or lookarounds, where the reference
model raises a bad-regex error (`Text.simpleRegex`). It now counts groups as the SQL writer
does and refuses those patterns too, in one definition shared by both
([#544](https://github.com/AlexanderNenninger/substrait-lean/issues/544)).

### `QUANTILE_CONT` between `-inf` and `+inf` raises (#561)

`QUANTILE_CONT` and `MEDIAN` whose neighbouring values are `-inf` and `+inf`
now raise a domain error in the reference, as a NaN created from numbers does
(`AggFn.makesNan`). IEEE's interpolation, and DuckDB's, is NaN there; the
reference used to clamp it to `+inf`, so engines disagreed. A plan that may
meet it is reported as a possible domain error, ruled out by a precondition
that bounds the column, and the SQL sverify writes for DuckDB raises where
the interpolation is NaN and no value is. Per D17, this changes the reference
and ships in a minor version bump.

### More of `ε`: scalar rules, thresholds and relative bounds

`epsilon_by_engine` now carries `ε` through `abs`, `FLOOR`, `CEIL`, `ROUND`,
casts to integers and `sqrt`, each by a rule proved in
`float-bounds/FloatBounds/Propagate.lean`
([#568](https://github.com/AlexanderNenninger/substrait-lean/issues/568)). A
comparison is exact where its sides' ranges, widened by `ε`, do not meet, so a
filter or key on it keeps the same rows; the contract reports per engine
whether every filter, key and sort does (`"rows_exact"`). A column whose
range leaves out zero gets a relative bound too, and a difference of nearly
equal values gets none
([docs/float-bounds.md](float-bounds.md#through-arithmetic)).

### Doubles: no operation creates `±∞` (#575)

The reference now raises where an operation on finite doubles overflows to
`±∞`: `+`, `-`, `*`, `/` and `power` (`1e308 * 10`, `power(0, -1)`), `exp`
past `709.78`, and a `SUM`, `AVG`, variance or covariance of finite values.
`verify` rules the error out by an inferred precondition, as for a `SUM` that
leaves 64 bits: a `SUM` or `AVG` of bounded values over a bounded number of
rows (`max_rows`) is proved finite (#85's error bounds), and elsewhere
`Report.assumed` lists the precondition ("stays finite where its inputs
are") and the job checks it on the data: the SQL sverify writes for DuckDB
raises `overflow to infinity` where it fails, and so does the Polars engine.
With `infer=False` it is an error that makes the report unproved. A plan verified
with `semantics="duckdb"`, where DuckDB's `±inf` is the answer, makes no such
assumption, and `Report.run` writes no check of it. `±∞` from
the data passes through as before. So a plan verified under the reference
creates no NaN and no `±∞` its inputs did not hold
([#575](https://github.com/AlexanderNenninger/substrait-lean/issues/575),
fact `duckdb-double-overflow`, spec gap `ST-9`).

### `Report.run` refuses an overflow to `±∞` before the run (#575)

`report.run(con, engine)` now checks the assumption that no operation on
finite doubles gives `±∞` on the data before the run, as it already did for
an assumed `SUM`: it runs the proved DuckDB translation first and refuses the
batch with a `PreconditionError` that names the operation, so nothing runs on
the engine. A refresh of several nodes stays atomic per node: the node whose
batch overflows writes nothing, while the stored nodes upstream of it, whose
results it reads, keep the epoch they committed.

### Bounds of one double operation, and `exp`

A double `+`, `-`, `*`, `/` or `exp` whose inputs' bounds keep the result
below the largest double no longer needs a "stays finite" check on the data,
and chains of them have bounds
([#582](https://github.com/AlexanderNenninger/substrait-lean/issues/582)).
`exp` propagates `ε` too, trusted to one ulp of the platform's `libm`
([docs/float-bounds.md](float-bounds.md#one-operations-bounds-and-overflow)).

### Preconditions that relate columns are used in proofs (#597)

A precondition of any shape, such as the implication
`(_.a <= 0) | (_.b < 0)`, is now kept whole as a fact about each row. A
postcondition that restates it is proved wherever the plan carries it
through: projections that keep its columns, filters, sorts, limits, joins
and `UNION ALL`s whose inputs all have it. Under a filter or in a `CASE`
branch, the disjuncts that cannot be TRUE drop out and the rest narrows the
columns: under `t.filter(_.a > 0)` the implication gives `b <= -1`, also
when `a` or `b` may be NULL. Before, these postconditions were reported as
"TRUE or FALSE". Filter conditions are kept whole the same way. Steps 1 and
2 of #597; see `docs/tasks.md`.

### `AND` and `OR` evaluate both operands, and the report says so (#604)

An error in either operand of `AND` or `OR` may raise, whatever the other
operand's value, as DuckDB and Polars evaluate both (decision D19 in
`docs/core-semantics.md`). The checker already analysed both operands. A
plan such as `filter((x != 0) & (10 // x > 1))` was proved only under the
precondition `x != 0` that `verify` inferred, and `Report.run` did not check
it, so a batch with `x = 0` raised on the engine (now refused: see the next
entry). The report now flags an error inside an `AND` or `OR`
(`Issue.under_and_or`) and suggests guarding the operation itself:
`(CASE WHEN x <> 0 THEN 10 // x END) > 1`, in Ibis
`ibis.cases((_.x != 0, 10 // _.x)) > 1`, which is proved without the
precondition.

### `Report.run` checks the preconditions first (#604)

`report.run(con, engine)` checks the report's preconditions on the tables
before the run, with or without `route=`: `requires` and the bounds `verify`
inferred. A batch that breaks one is refused with a `PreconditionError`
that names it, and nothing runs, as the reference's first guarantee promises.
Before, a plan proved under an inferred precondition (such as `x != 0` for
`filter((x != 0) & (10 // x > 1))`) ran on the batch and raised on the engine.
`check_inputs=False` skips the check for a caller that has made it already,
and gives up the guarantee on data that breaks a precondition.
`Node.refresh` already checked them on each batch.

### Constants that raise raise for the whole plan (#609)

A constant subexpression that raises, such as `1 // 0 = 1` in a later
`CASE WHEN`, now makes `verify` report the plan as raising, whatever the data
and whichever branch the rows take. DuckDB evaluates a `CASE`'s constant
conditions when it plans the query, so such a plan raised on any data, an
empty table included, though `verify` had proved it. The issue is flagged
`constant`, and the report says no precondition rules it out (D21). This
changes the reference and ships in a minor version bump (D17).

### `ABS` of a narrow integer

`verify` no longer crashes on `abs` of an `int8`, `int16` or `int32` column ([#616](https://github.com/AlexanderNenninger/substrait-lean/issues/616)). The model checks `ABS` at the column's width, as DuckDB does: `abs(-128::TINYINT)` raises, where the model gave 128 and the written plan returned it as a BIGINT, and the inferred bound stays within the column's type: `v >= -127` for an `int8`. An inferred bound never reaches `2**63`, and a SQL comparison of a narrow column with a constant that fits it compares the column itself, so such a bound in `requires` is used by the proof.

### The smallest BIGINT in messages

Reports and counterexamples print the smallest `BIGINT`, `-9223372036854775808`, as an integer; they showed it as the double `-0.000000d` ([#619](https://github.com/AlexanderNenninger/substrait-lean/issues/619)).

### Rankings with their own ORDER BY are refused

The SQL lift refuses `rank`, `dense_rank`, `row_number`, `percent_rank` and `cume_dist` with an `ORDER BY` of their own (`cume_dist(ORDER BY id) OVER (… frame)`), which DuckDB ranks within the frame. They were lifted as a plain rank over the partition, a wrong result in Lean and in the written SQL ([#625](https://github.com/AlexanderNenninger/substrait-lean/issues/625)).

### Three SQL lift refusals

The SQL lift refuses `x IN map(…)`, which it read as `FALSE`; an `INTERVAL '… ago'`, whose `ago` SQLGlot drops from a single unit (upstream/bugs/SG-8.json); and a cast to `TIMESTAMP(p)` for p from 0 to 3 or 7 to 9, which DuckDB keeps at seconds, milliseconds or nanoseconds where the lift kept microseconds. Each gave a wrong result in Lean and in the written SQL ([#626](https://github.com/AlexanderNenninger/substrait-lean/issues/626)).

### Times in nanoseconds are refused

A table with a column of times in nanoseconds (`time64[ns]`, DuckDB's `TIME_NS`) is refused when it is added: Ibis's time type has no unit, so the plan read the column as microseconds while the engine kept the nanoseconds, and a `::TIME` cast was lost ([#627](https://github.com/AlexanderNenninger/substrait-lean/issues/627)). Cast such columns to `time64[us]` first.

### Decimals in lists and structs print with their scale

Rows and counterexamples print a decimal inside a list or struct with its scale: `[1.0, 2.5]` for a `DECIMAL(4, 1)[]`, which printed as `[10, 25]` ([#628](https://github.com/AlexanderNenninger/substrait-lean/issues/628)). The values `Rel.eval` and the written plans compute were right.

### Reports and refusals in the user's terms (#655)

- Issues name columns and the Ibis or SQL operator (`total // qty`,
  `sum(x)`, `x / 0`) where Lean's notation said `($3 / $2)` or `$1`, and a
  domain error of a double `SUM` names its cause (NaN from +inf and -inf).
- An inferred precondition says where it came from: `requires t: (_.qty !=
  0) (inferred from total // qty)`, and a batch that breaks it is refused
  with the fix (filter those rows first, a CASE, or state it).
- The AND/OR hint writes out the guard for the user's division; the
  "it comes from it divides by 0" hint names the constant divisor.
- No more "assumes … stays finite" next to "may fail: division by zero"
  for the same operation; the NULL hint names the nullable columns and is
  dropped where none is; an unproved key says to add `sv.unique(...)`.
- An engine setting refuses only where the plan relies on it (a sort's
  NULLS LAST is spelled out, so `default_null_order` warns), and the
  refusal gives the `SET GLOBAL …` that restores it.
- A refused transfer leads with "verify with semantics='reference' to run
  on polars".
- Function refusals use the Ibis or SQL name (`median() or quantile()`,
  `re_extract()`), say which engine runs it and link #271 in full;
  `now()`, `current_timestamp` and `random()` in SQL are refused as
  non-deterministic; the SQL lift quotes the SQL, not SQLGlot's node.
- Refusals name a stored node by its transform (`mean (stored as m)`), and
  the fix for a non-deterministic result is kept on every route.

### Inferred preconditions are errors by default: `on_inferred=` (#655)

A precondition sverify infers to rule out a runtime error (`amount * 2` needs
`_.amount < 2**62`, `total // qty` needs `_.qty != 0`) is no longer assumed
silently, since checking it on the data refuses batches the user never asked
to refuse. `sv.verify` and `sv.transform` take `on_inferred=`:

- `"error"` (the default): the plan is not proved without it. The report
  lists each one under `needs:` (`Report.needed`) with where it came from and
  the fixes: declare it in `requires` (each run then checks it on the data),
  or rewrite so no row needs it (filter those rows first, or a CASE). A
  transform raises `VerificationError`, and `Report.run` and `refresh` refuse
  the plan with the same text.
- `"warn"`: assumed and checked on the data as before, with an
  `InferredPreconditionWarning` naming each one.
- `"silent"`: assumed and checked as before.

`infer=False` still turns inference off: an overflow is then an error whose
hint names the bound. Declared `requires` are checked on the data as before.
`SUM`s assumed to fit and double operations assumed to stay finite
(`Report.assumed`) are not inferred preconditions and keep their run-time
checks.

### Route classes: exact, observed, shim, refused (#655)

A route's class (`Route.cls`) is one of four: `exact` (every result the
engine gives is one the reference allows; was `refines`), `observed` (equal
to one up to an observation; was `refines_up_to` and `approx`, since a
tolerance is an observation of doubles), `shim` and `refused`. An observed
route keeps the observation in `Route.observation` (its components, and the
tolerance the plan's bound gives) and whether that bound is proved in
`Route.bound_proved`. Messages and docs say "observation" where they said
`q`; sverify reads a choices row's `"observation"` and `"rerun_observation"`
keys, and still the checker's `"q"` and `"rerun"`. `docs/realizability.md`
labels its cases the same way.

### Doubles into a sink work without extra settings (#655)

A sink's `reproducible` now defaults to rows as a multiset, doubles within
the bound the checker proves for the plan (`Report.epsilon`), and other
values exact: `sv.equivalent(floats="plan")`, the new `floats="plan"`
level. A run whose `ensures` names no observation checks the engine against
the same default, except in the double columns a proved postcondition
reads, which keep their exact value. So a mean into a `DeltaSink` refreshes
on DuckDB and Polars with no `reproducible=` and no `ensures`. A sink whose
consumers need the same bits on a rerun states `reproducible=sv.equivalent()`.
A refusal over a tolerance names the smallest one that passes.

### Suggestions that make a plan verify (#655)

- A postcondition that fails only where a column is NULL (`TRUE or NULL`)
  gets an `IS NOT NULL` precondition on the input column it reads
  (`length(s) >= 0` needs `_.s.notnull()`), inferred and reported under
  `on_inferred` like a bound: listed under `needs:` by default, assumed with
  `"warn"` or `"silent"`. A postcondition that may also be FALSE no longer
  gets the NOT NULL advice.
- A result not determined up to row order names the `sv.unique(...)` that
  determines it, the partition (or grouping) and order columns of its
  windows and ordered aggregates (`Report.ties`); a route refused for a rerun
  carries it in `Route.suggested` and its message.
- A route refused because the plan's bound on doubles exceeds a stated
  tolerance (in `ensures` or `reproducible=`) names the `sv.max_rows(N)`
  under which it fits, the bound growing linearly with the rows, or says
  that no row cap does (`Route.suggested`).

### Unproved plans no longer run silently (#655)

`Report.run`, `Node.refresh` and a group's `refresh` refuse a plan whose
report is not proved, with what was not proved in the user's terms:
`refused on duckdb: not verified: may fail: domain error: sum(x) (see
report.errors)` (`sverify.errors.RouteError`). `unverified=True` runs it
anyway and says so: an `UnverifiedRunWarning`, the route `"unverified"` in
`Report.routes` or `StageRefresh.route`, and `sverify.verified: false` in
the result's schema metadata. `route="auto"` is the default: every run
chooses how its proof reaches the engine (`sverify.routes.choose`), and
`route=None` is gone.

### A verified plan for any Substrait consumer

`report.to_substrait(format="json" | "binary")` returns the verified plan for
any conforming consumer of Substrait 0.106, with each option the proof
depends on pinned in the plan, and its contract (`requires`, declared,
inferred and assumed, and `ensures`, with a manifest) as metadata in the
plan's `advanced_extensions`. `shims="apply" | "annotate" | "refuse"`
decides what happens at a spec gap: rewrite it into well-specified
Substrait, ship it as an assumption, or refuse. `sv.from_substrait` reads an
export back and proves its contract again; `report.substrait_contract()`
gives the contract as JSON for a sidecar, and `sverify.errors.ExportError`
names the gap a refusal meets
([#664](https://github.com/AlexanderNenninger/substrait-lean/issues/664),
[docs/how-to-export.md](how-to-export.md#exporting-to-substrait)).

### Proved file pruning: Iceberg, string bounds, NaN and implied predicates

`IcebergSource` takes `where=` as `DeltaSource` does: the source is the rows
on which the condition is TRUE, and snapshots, native scans and appends read
only the data files whose statistics do not rule it out. Both sources now
also skip files by string bounds, which Delta and Iceberg may cut to
prefixes, for `=`, `<`, `<=`, `>`, `>=` and `IN` of a string column and a
literal. `SubstraitLean/Pruning.lean` proves the criterion against the exact
statistics semantics, with NULL counts, NaN left out of double bounds and
truncated string bounds, and that every plan linear in the source gives the
same result from the files kept (`Rel.eval_pruned`). For `amount * 2 > 100`,
pyarrow's statistics pushdown reads every file and sverify skips those with
`amount <= 50` (`test_iceberg_where_skips_files_the_reader_would_scan`).

A node now also prunes from predicates its view implies on a source and the
query does not state. With `o.ts >= c.since` in a join of orders and
customers, and `since >= DATE '2026-01-01'` among the customers'
preconditions, the orders source reads only orders from 2026 on and skips
older files. Lean derives the predicate from the preconditions, Delta CHECK
constraints and source conditions, and proves that the view's result is the
same (`Rel.need_eval` in `SubstraitLean/Implied.lean`). `Report.implied`
lists the predicates a transformation implies on its inputs
([#81](https://github.com/AlexanderNenninger/substrait-lean/issues/81)).

### Per-expression guard elimination

Guard elimination dropped the run-time checks of a whole plan or none of
them (`Report.guard_free`). A report now lists the expressions that cannot
raise on data that meets the preconditions, `Report.unchecked`, and
`to_sql(plan, dialect, unchecked=report.unchecked)` leaves out only their
checks: in `SELECT a // b, a * b` with `b >= 1`, the division loses its
`CASE` and the product keeps its overflow check. `Rel.evalG_marks` in
`SubstraitLean/Guards.lean` proves the result unchanged
([#83](https://github.com/AlexanderNenninger/substrait-lean/issues/83)).

### The chaos suite fails again on the signatures of #515, #516 and #517

Their fixes are on main, so `python/tests/chaos/known.json` no longer lists them, and a scenario that hits one again fails the run.

### A crash-injection suite for pipeline execution

`python/tests/chaos/` fails refreshes on purpose: an exception or a SIGKILL at
each step of a refresh (reading a source, the engine, the pipeline's state,
the cursors, a Delta or Iceberg sink before, during and after its commit),
an object store that goes away and comes back, sources that change or
vanish mid-refresh, and two processes racing on one sink. After each, the
same process or a fresh one refreshes, and every sink must equal a full
recompute of its inputs, with its epoch the sum of the versions it records.
Each failed scenario streams a record to a JSONL ledger, and
`python -m sverify_dev.chaos summarize` groups the failures by signature.
`poe test-chaos` runs it; `qa` and CI leave it out. It found
[#515](https://github.com/AlexanderNenninger/substrait-lean/issues/515),
[#516](https://github.com/AlexanderNenninger/substrait-lean/issues/516) and
[#517](https://github.com/AlexanderNenninger/substrait-lean/issues/517).

### Examples and searchable ledgers on the docs site

The docs site has two new sections. Examples
([docs/examples.md](examples.md)) shows sverify's features in eight short
steps: a contract proved and run, SQL through `sv.verify`, inferred
preconditions refusing a bad batch before the run, routes to Polars and their
classes, doubles within a tolerance, a reproducible sink kept up to date,
a plan checked under DuckDB's profile, and Substrait's own semantics. Ledgers
renders the upstream ledger (bugs and Substrait spec gaps), DuckDB's and
Polars's characterization facts, the checklist's coverage per engine and the
realizability table from their JSON at build time, one anchor per entry, so
the site's search finds an entry by id, engine, function, option or text, and
the ledgers' index filters them. The README and the tour's notebooks describe
routes, observations, reproducible sinks, the inputs checked before a run and
the stricter reference.

### No more hangs when DuckDB frees a resident table

A refresh could hang for good in `sverify._duckdb.cursor`: opening a cursor
holds the module's lock, and when the garbage collector ran then, a
resident table's finalizer (`forget`) waited on the same lock. The lock is
now reentrant, and `collect` keeps what a finalizer queues while it runs
(`tests/test_duckdb_lock.py`).

### `homelab_qa.sh` takes its worker count, niceness and directory prefix from the environment

`PYTEST_XDIST_AUTO_NUM_WORKERS`, `HOMELAB_QA_NICE`, `HOMELAB_QA_PREFIX` and `HOMELAB_QA_CHECK_GENERATED` override the defaults (6, 10, `substrait-lean`, true). The Lean build and the tests run in separate memory scopes, the build's capped by `HOMELAB_QA_BUILD_MEMORY_MAX`, so the background chaos run can build at 8 GB and test at 2 GB beside one QA run.

### Notebook 5 no longer pins SQLGlot

`05_pipelines_and_engines.py` pinned `sqlglot==30.27.0`, which conflicts with
sverify's `sqlglot~=30.17.0` from PyPI, so the notebook couldn't be published
for 0.4.0. It now takes SQLGlot from sverify.

### `power(-inf, y)` raises for a fractional `y`

`power(-inf, y)` for a finite `y` that is not an integer is now a domain
error of the reference, as `power(-8, 0.5)` already was. IEEE 754 gives `+inf`
(`y > 0`) or `0` (`y < 0`), as DuckDB does, but Polars's `** 0.5` gives NaN;
raising lets every engine run a verified plan without a shim. A plan that may
meet it is reported as a possible domain error, ruled out by a precondition
such as `x > float("-inf")` on the base. Integer exponents keep IEEE's value
(fact `duckdb-R15-power-neginf`). Per D17, this changes the reference and
ships in a minor version bump.

### DuckDB's statistical aggregates are proved

DuckDB's `VAR_*`, `STDDEV_*`, `COVAR_*` and `CORR` (Welford's update with
Chan's merge) are proved to have the properties the reference allows, so
their `stat_algo` row rests on a proof
([#444](https://github.com/AlexanderNenninger/substrait-lean/issues/444),
[docs/float-bounds.md](float-bounds.md)). Polars's stay tested.

### Tie order is open in the reference

The reference that plans are verified under leaves the order of ties open
(`tie_order`, `tie_pick`); the deterministic profile fixes it (D24,
[#679](https://github.com/AlexanderNenninger/substrait-lean/issues/679)).
`verify` proves postconditions and keys over every order of the ties: a
postcondition over a window, `first()`, `group_concat()` or a `LIMIT` over
ties is proved when it holds for every order, where the report used to say
`undetermined`. `Report.tie_places` names each window, ordered aggregate and
`LIMIT` whose order is not total.

### Reports as data for tools built on sverify

What sverify-dbt, a package that checks dbt projects with sverify, needed
from the public API
([#177](https://github.com/AlexanderNenninger/substrait-lean/issues/177);
the gaps left open are [#699](https://github.com/AlexanderNenninger/substrait-lean/issues/699) to [#710](https://github.com/AlexanderNenninger/substrait-lean/issues/710)):

- `sverify.errors.Unsupported` is the one class every refusal raises: the
  SQL lift's and the Ibis producer's, the SQL writer's and the Polars
  translator's derive from it. `sverify.engines.Unsupported` is the same
  class; before, `verify`'s refusals of SQL escaped
  `except sverify.engines.Unsupported`.
- `Report.needs` lists the preconditions `on_inferred="error"` needs as
  `Needed` records: table, column, comparison, bound, the condition as SQL
  and as the Python `requires` takes (`code`, `_.qty != 0`), and the
  runtime error each rules out.
- `CheckedCondition.reason` says why a postcondition is not proved, as a
  code (`"not_a_key"`, `"may_be_false"`, `"may_be_null"`, `"ties"`, …), and
  `CheckedCondition.condition` is the condition as it was given.
- `verify(tables=...)` takes DuckDB's type names (`{"id": "BIGINT", "name":
  "VARCHAR NOT NULL"}`) beside Ibis's.
- The SQL lift reads `IS [NOT] TRUE` and `IS [NOT] FALSE`.
- The checker's pipes close when it stops, so a script no longer ends with
  a `ResourceWarning`.

### Deterministic runs name the open ties

`choose(deterministic=True)`, an incremental refresh and a sink's
`reproducible=` ask for the deterministic profile (D24,
[#679](https://github.com/AlexanderNenninger/substrait-lean/issues/679)). A
plan whose ties stay open is refused there, and the reason names each window,
ordered aggregate or `LIMIT` (`Report.tie_places`). Without them the plan
runs with the engine's own order of the ties, which every proof covers. The
catalogue accepts any order the reference allows (`substrait-check
--eval-choices`, `sverify.testing.lean_choices` and `allows_rows`), so
`iot-downsample` and `pa-string-agg` match on DuckDB without `tie_order`.

### Reading a contract's proof without running it

For tools that read a proof, such as an editor, a CI step or dbt
([guide](how-to-command-line.md#checking-without-running), #682):

- `ContractedTransform.check(**schemas)` proves a transform's contract for
  input schemas and returns the `Report`. It raises no `VerificationError`
  and reads no data. `sv.ContractedTransform` is exported, the type
  `@sv.transform` returns.
- `Report.route(engine)` gives the route a run would take and the plan's
  class there (exact, observed, shim or refused), without running it.
- `Report.inputs` gives the schemas of the input tables.
- `CheckedCondition.message`, `Issue.message`, `Issue.assumption` and
  `Report.notes` give the lines `str(report)` prints.
- `Issue.suggested` gives the preconditions that rule an issue out, per
  table, as data.
- The `SVERIFY_COUNTEREXAMPLES` environment variable sets the counterexample
  budget of `sv.verify`, transform calls and `check`; 0 skips the search.
  The default stays 200.

### One model for doubles; every route has a class

Stating no observation, `sv.equivalent(floats="plan")` and the plan's own
bound are one observation (#689). `report.observation` prints it with the
bound, `equivalent(floats=plan, ≤ 2.2e-10)`, and `report.observation.equal`
compares doubles within it. A postcondition that reads a double keeps its
exact value under a stated `floats="plan"` as it does without one.

`verify` checks a stated tolerance (`abs`, `rel` or `ulps`) and
`floats="exact"` against the plan's bound on each engine
(`report.floats_on`). The report's `observes:` line shows the plan's bound
beside the tolerance and the engines that meet it; where none does, the plan
is not proved and the line gives the reason and a tolerance that would do.
A run used to refuse a too-tight `rel` or `ulps` only at run time.

A route prints `rows='multiset'` for a plan with no `ORDER BY`, and the
Substrait manifest's `class` is `observed` for a plan with a bound on its
doubles, as its routes are. `Observation`'s repr is its `equivalent(...)`
form.

Every verified run records one of the four classes in `Route.cls`: a plan
whose options have no row in the engine's tables, such as a `LAG` over a
unique key, is `exact` on tested evidence (#696).

### Docs: Ibis `//` floors and `%` truncates, and a hint for the pair

The guide has a section, "Integer division in Ibis and SQL", with the quotient and remainder of `-7` under each front end and semantics ([#693](https://github.com/AlexanderNenninger/substrait-lean/issues/693)). A report carries a hint when one plan uses Ibis `//` and `%` on the same operands, since `q * d + r == x` fails for negative `x`. Ten wrong statements and gaps in the README, `docs/` and the `Contract` docstring are fixed ([#698](https://github.com/AlexanderNenninger/substrait-lean/issues/698)).

### `MIN` and `MAX` of doubles run on Polars

`MIN` and `MAX` of doubles, as aggregates and as window functions, run on
Polars by `route="auto"` ([#697](https://github.com/AlexanderNenninger/substrait-lean/issues/697)).
Polars's `min` and `max` skip NaN and may keep either zero
([polars-min-max-nan](../engines/polars/facts/polars-min-max-nan.json),
[polars-min-max-zero](../engines/polars/facts/polars-min-max-zero.json)):
the translation gives `MAX` of a group with a NaN as NaN, the greatest double,
and reads both results with one zero. The shim `max_nan_greatest` and
`Polars.min_ignore_nan` are proved in `SubstraitLean/PolarsShims.lean`, and
the route's class is `shim`.

### Ranks need no key, and keys pass through joins

`RANK`, `DENSE_RANK`, `PERCENT_RANK` and `CUME_DIST` give tied rows the same
value, so a window of them is deterministic without a key on its order
(`window_tieFree`).

Columns that an inner join's condition or a filter's equality ties together
count as one column for keys (`KeyOn.eqVariants`,
[#694](https://github.com/AlexanderNenninger/substrait-lean/issues/694)).
After `p JOIN customers c ON c.customer_id = p.customer_id`, a key on
`p.customer_id` is a key on `c.customer_id` too, so a dbt model that projects
the dimension's column proves `unique(customer_id)`, and a window ordered by
`revenue DESC, c.customer_id` is determined. A left join's right copy stays
out: its unmatched rows hold NULL there.

Both come from the API critique
([#686](https://github.com/AlexanderNenninger/substrait-lean/pull/686),
[#679](https://github.com/AlexanderNenninger/substrait-lean/issues/679)).

### Reports and exceptions in your terms, hints a proof has checked

- A report names each issue by the expression you wrote: Ibis's `//` is one
  issue, `(price - cost) * 100 // price`, where it was ten about the
  reference's rewrite of it; a column computed on the way has its name
  (`ts - lag(ts)`, `sum(amount)`, `mean(temp_c) or std(temp_c)`), never a
  position like `$1`; a cast reads `CAST(amount AS DECIMAL(10, 2))`, an
  interval `ibis.interval(minutes=5)`, and conditions print `datetime(9999, 1,
  1)` where they printed `datetime.datetime(9999, 1, 1, 0, 0)`
  ([#687](https://github.com/AlexanderNenninger/substrait-lean/issues/687)).
- A report's first line is its verdict, `proved` or `NOT proved:` with what
  is missing, counted (`Report.verdict`). A `VerificationError`'s message is
  that count, then one line per finding with its hint, each hint once; the
  full report is `e.report`.
- Route lines lead with the class, in words: `shim (integer division
  rewritten to truncate); evidence proved`, `observed: doubles within
  abs=2e-07; evidence tested`. `Route.reason` keeps the long form.
- The ties note names functions in your transformation's language, and
  messages say "the checker" or "sverify" where they said "Lean".
- `sv.approx` checks its condition when you call it, an Ibis typing error in
  a condition names the condition (`ensures condition 2, …, does not
  type-check`), and a checker built before a change to the Lean sources
  raises `CheckerVersionError` with the command that rebuilds it.
- Every hint carries code a proof has checked, or there is none
  ([#688](https://github.com/AlexanderNenninger/substrait-lean/issues/688)):
  bounds that rule an overflow out are verified again before they are shown;
  a key is suggested on the input it comes from only where it proves the
  output's key, and a key lost through a join says so; a postcondition that
  fails only on a NULL output suggests allowing it
  (`(_.sd_t >= 0) | _.sd_t.isnull()`); the AND/OR hint fires only on an `&`
  or `|` you wrote; the ties note suggests a `unique(...)` only where it
  determines the result.

### Guarded double arithmetic raises nothing, and keeps its sign

Under `semantics="duckdb"`, `+`, `-`, `*` and `/` of doubles no longer
report a domain error. DuckDB gives NaN for `inf - inf`, `0 * inf` and
`inf / inf`, and the lift writes that NaN as a `CASE` around the
operation. The check now sees that the `CASE` rules the NaN out: a
condition joined with `AND` leaves its `ELSE` branch with alternatives
(`Expr.cstrAlts`), and `x ≠ 0` or `x ≠ ±inf` rule out a NaN case
([#702](https://github.com/AlexanderNenninger/substrait-lean/issues/702)).
A query's own `CASE WHEN x <> 0 AND y <> 0 THEN x * y END` benefits too.

A sum or product of non-negative doubles, and a quotient of one by a
positive one, is proved at least `0`: rounding keeps the sign. `x * y` of
`x, y ≥ 0` used to be bounded below by `-8.9e-16`, so `SUM(qty * price) >= 0`
was not proved. The three facts this rests on are proved in
`float-bounds/` ([#441](https://github.com/AlexanderNenninger/substrait-lean/issues/441)).

### The SQL lift reads md5 and sha256

DuckDB SQL with `md5(s)` or `sha256(s)` is lifted as the digests the Ibis
producer already wrote for `hexdigest`, where it used to be refused. A
dbt surrogate key from `dbt_utils.generate_surrogate_key` now verifies, and
its `not_null` test is proved
([#725](https://github.com/AlexanderNenninger/substrait-lean/issues/725)).

## 0.4.0 (2026-11-03)

### Breaking changes

Upgrading from 0.3.0, check these first. Each has its own entry below.

- `sv.sql(query)` uses the reference semantics by default, as `sv.verify` and
  `@sv.transform` do (#411). Write `sv.sql(query, semantics="duckdb")` where
  you relied on DuckDB's NaN and `±inf`.
- SQL strings are DuckDB's SQL, read by sverify's own lift. DataFusion's SQL
  planner (#211) and Isthmus (#253) are gone as frontends:
  `sverify.engines.isthmus_json`, `sverify.engines.SQL_PRODUCERS`,
  `sv.connect(sql_producer=...)`, `SVERIFY_ISTHMUS` and `sverify.engine.to_sql`
  are removed. In DuckDB's SQL `7 / 2` is 3.5; write `7 // 2` for integer
  division. `sverify.engines.to_sql` writes SQL from a checked plan.
- `@sv.transform(strict=True)` is `@sv.transform(infer=False)`, and
  `ContractedTransform.strict` is `.infer`, with the opposite truth value
  (#409). `strict=` still works and warns.
- `sv.references(col, table, other)` is
  `sv.references(col, to=other_table.other)` (#412). The positional form still
  works and warns.
- `Connection.datafusion` is deprecated and warns (#413). Run DataFusion
  through `engine="datafusion"`.
- Integer overflow at the declared width is an error that makes a report
  unproved, where it was a warning (#202). Inferred bounds (#244) discharge
  most of it; for the rest, the report's hint names the bound to add to
  `requires`. An integer `SUM` that may overflow is listed in
  `Report.assumed` and checked on the data.
- A double divided by zero raises (#204), and no operation creates a NaN
  (#257): `verify` reports both unless the plan rules them out. Bound the
  divisor or the operands in `requires`, or filter.
- Strings have fewer than 2³² characters, and `substring` with an offset or
  length outside that range is an error (#336). `verify` reports it for a
  column offset unless `requires` bounds it, for example
  `_.start >= -2**32` and `_.start < 2**32`.
- Arithmetic on `FLOAT` (fp32) is refused (#208); cast to `DOUBLE` first.
- No wheels for Intel macOS. There pip and uv build sverify from the sdist,
  which needs [elan](https://github.com/leanprover/elan).
- The maintainer tooling (`sverify.coverage`, `sverify.catalogue`,
  `sverify.fuzz`, `sverify.duckdb_fuzz`, `sverify.slt`, `sverify.examples`)
  is no longer in the wheel.

### DuckDB writes Delta and Iceberg sinks

When a node runs on DuckDB, its `DeltaSink` and `IcebergSink` have DuckDB
write the Parquet files, and sverify commits them with the contract and the
epoch, exactly once as before. The state and the rows never pass through
Python. A Delta change rewrites only the files that hold deleted rows and
adds a file of the new rows, in one commit with delta-rs's statistics; an
Iceberg change is a data file with field ids and a position delete file.
Other engines, partitioned or remote tables, and an overwrite by another
plan write through delta-rs and pyiceberg as before.

A Delta sink no longer mistakes its own constraint for a foreign one when the
node's guarantee has a decimal number: Delta stores `x >= 0.0` as `x >= 0`
(#173).

### Incremental views keep their state in DuckDB

On DuckDB, an incremental view's state no longer lives in Python: DuckDB
holds it between refreshes, and the view's rows are a DuckDB view of it. On
every engine, states and changes are added up by one plan Lean checks (a
union, grouped by every column, with the weights summed), so they group rows
as the model compares them: one NaN, `-0.0` equal to `0.0`, lists by their
elements. Sinks compute their change with the same plan (#173).

A view's rows, and what a sink writes, come in no particular order, as a
SQL query's do; before, they kept the order in which rows first appeared.

### Refreshes on DuckDB cost what changed

On DuckDB, a refresh no longer rebuilds a view's whole state. The merge plan
adds the change to the state rows it touches, and DuckDB replaces those rows
in place, in one transaction for every view: a refresh that changes ten rows
of a view of ten million costs about ten rows. Sinks write the sum of the
view's changes since the state they wrote. A view whose new contents a
recomputed view or `refresh(audit=True)` reads first is still merged in full
(#173).

### Delta and Iceberg tables read natively by DuckDB

On DuckDB, a `DeltaSource` or `IcebergSource` is no longer loaded into
Python. The pipeline holds the Parquet files of the table's version, chosen
by sverify's own pruning (#81, #108), with the rows that deletion vectors or
position delete files remove, and DuckDB reads them with `read_parquet`.
Refreshes keep the table as the files of the new version. Partitioned tables,
Delta column mapping, renamed Iceberg columns, equality deletes, object
stores and the other engines read through Arrow as before.
`scripts/bench_io.py` measures reading, refreshing and writing at scale (#173).

### The reference is a relation: an engine returns an allowed result or raises

`docs/reference-semantics.md` now defines correctness through the set of
results the reference allows for each input (`Rel.Allowed`,
`core/Sverify/Core/Allowed.lean`). The set holds more than one result where the
reference leaves a choice to the engine: the order of rows and of ties,
`FIRST`/`LAST` and `distinct(on=)` without an order, the order in which a double
`SUM` or `AVG` adds (#85), and the statistical aggregates. `Rel.eval` is one
allowed result (`Rel.eval_allowed`); a plan without choices allows only its
rows (`Rel.allowed_perm_eval`); rewrites are refinements (`Rel.Refines`); and
the DuckDB shim and guard elimination return allowed results. The page also
lists where the reference overrides Substrait (one zero, one NaN, the size
hypothesis), states principle 3 as "Every engine can follow it with reasonable
effort", and notes that `fp32` arithmetic is refused until #417.

### Integer overflow is an error at the declared width

Breaking: `+`, `-`, `*` and negation of integers whose result does not fit
its declared type (`BIGINT`, or `INTEGER`, `SMALLINT`, `TINYINT`) raise, on
every engine, where a plan omits `overflow` or asks for `ERROR` (#202). An
overflow `verify` cannot rule out makes the report unproved; it was a "may
wrap around" warning. Inferred bounds (#244) discharge most of these, and the
report's hint names the bound to add to `requires` for the rest. The
arithmetic sverify adds itself (0-based `row_number`, `find`, floor
division) is proved free of overflow, under the hypothesis that a window
reads fewer than 2⁶² rows (#254).

### An integer `SUM` that may overflow is an assumption checked on the data

`verify` no longer treats a possible integer `SUM` overflow as a warning. Where
the plan bounds a group's rows (a `VALUES` list, a `FETCH` count, an aggregate
without groups) and `requires` bounds the column, the overflow is ruled out.
Elsewhere sverify assumes each sum fits 64 bits, as it assumes inferred bounds
(#244), and lists it in `Report.assumed`; the SQL it writes checks it on the
data while the job runs. With `infer=False` it is an error that makes the
report unproved. A row cap (`sv.max_rows`, #219) discharges it statically. A
window `SUM` or `AVG` whose frame may hold both `+inf` and `-inf` is now
reported as a domain error, as the grouped one is (#257).

### A double divided by zero raises

`x / y` and `x % y` on doubles raise on a zero divisor, as on integers, when
the plan omits `on_division_by_zero` or asks for `ERROR` (#204). `verify`
reports "division by zero" unless the plan rules it out (`y > 0` in
`requires`, a filter, `NULLIF(y, 0)` or `CASE WHEN y <> 0`). A plan that asks
for `IEEE`, `LIMIT` or `NULL` gets that. Under `semantics="duckdb"`, SQL
divides as DuckDB does, giving `±inf` or NaN.

### Fixed: aggregates of double constants, casts between dates and timestamps

The reference computed two kinds of plans wrongly (#201). An aggregate of a
double constant read the constant as an integer: `SUM(CAST('inf' AS
DOUBLE))` is now `inf`, and `avg(42) OVER ()` is `42.0` (#205). A cast
between a date and a timestamp kept the number of days or microseconds: a
date now becomes midnight of that day, and a timestamp rounds down to its
day, before 1970 too. A comparison of a date with a timestamp without a cast
is refused (#206).

### Lists compare element by element

`<`, `>`, `ORDER BY`, `MIN` and `MAX` on lists order them lexicographically,
a proper prefix first (#207). A NULL element that decides a comparison makes
it NULL (`[1, NULL] < [1, 3]`); in `ORDER BY`, `MIN` and `MAX` NULL elements
sort after every other value
([reference semantics](portable-semantics.md)).

### Arithmetic on `FLOAT` (fp32) is refused

The reference computed `FLOAT` arithmetic in doubles, so `2e38::FLOAT / 0.1`
gave `2e39` where every engine gives `inf`. Arithmetic on `FLOAT`s and casts
to `FLOAT` are refused until binary32 is modelled (#208, #417). Reading a
`FLOAT` column, comparing it and widening it to `DOUBLE` are exact and keep
working; cast to `DOUBLE` first to compute with it.

### `avg` of integers follows the plan's output type

An `avg` of integers whose plan declares an integer result, as Substrait's
`avg` of `i64` does, is the exact mean truncated toward zero; a declared
`fp64` result is the mean as a double (#209). Other output types are refused.

### `substring` counts a negative start from the end

A plan that omits `negative_start` counts a negative start from the end of
the string, as DuckDB does: `substring('hello', -2, 2)` is `'lo'` (#209).
A plan that asks for `LEFT_OF_BEGINNING` gets that, and `ERROR` is refused.
The SQL writers and Polars rewrite the start before calling the engine's
`substring`.

### SQL strings are DuckDB's SQL, through sverify's own lift

`sv.sql`, `sv.verify` of a SQL string, SQL conditions in contracts, Ibis's
`Table.sql` and `Backend.sql`, and `sverify.engines.substrait_json` now read
**DuckDB's SQL** and plan it with sverify's own SQLGlot lift
(`sverify.sql_lift`, #239). DataFusion's SQL planner is gone as a frontend
(#211); DataFusion stays an execution backend (`engine="datafusion"`), and SQL
strings no longer need the `datafusion` extra.

This changes what some SQL means. In DuckDB's SQL, `/` divides as doubles
(`7 / 2` is 3.5; integer division is `//`), `1.5` is a `DECIMAL(2, 1)` rather
than a double, and NULLs sort last in both directions. A double divided by
zero raises under the reference semantics, the default (#411), and is `±inf`
or NaN with `semantics="duckdb"`. The entries for #240 list what the lift
reads; anything else is refused, saying what. Write those queries in Ibis
meanwhile.

### Row caps prove integer SUMs fit

A row cap `sv.max_rows(n)` in `requires` now proves integer `SUM`s fit 64
bits (#219): a `SUM` of values in `[-m, m]` over at most `n` rows, with
`n · m < 2⁶³`, is no longer an assumption checked on the data
(`Report.assumed`). Lean carries the caps through filters, unions, limits,
aggregates and joins. A join on a `unique` key of its right side keeps the
left side's rows (`Rel.capJoins_eval`), where a product would be far too
large. Caps are now:
- proved from the record counts of a Delta or Iceberg table's files;
- checked on every batch of an incremental view;
- proved in `ensures`.

`Report.rows` bounds the output's rows, and the SUM hint names the cap that
proves a sum fits.

### Casts between doubles, decimals and integers keep their bounds

- `CAST(x AS DECIMAL(p, s))` of a double whose bounds are known no longer
  reports a failed cast or a precision overflow when the casts of the bounds
  fit: after `WHERE f BETWEEN 0 AND 100`, `CAST(f AS DECIMAL(10, 2))` is safe
  (#223).
- `CAST(d AS DOUBLE)` of a decimal keeps the decimal's bounds, as
  `CAST(n AS DOUBLE)` of an integer already does. TPC-H Q08's contract is now
  proved, and Q14's division can no longer be by zero.
- The reference computes these conversions exactly (the nearest double,
  halves to even; `round(x · 10ˢ)` in doubles for the cast to a decimal) and
  states what they keep: monotone, within `2⁻⁵³` relatively, exact for
  integers up to `2⁵³`, which survive the round trip to a double and back.

### Benchmark catalogue refreshed for 0.4.0

The catalogue's 54 benchmark queries were probed again on 0.4.0. 53 are accepted and 53 now have a contract, of which 46 are proved and 49 run as verified SQL on DuckDB (#229). New contracts: TPC-DS q27 and q36 (ROLLUP lifts since #306) and H2O groupby q9 (`corr`). A query written in SQL now states its contract as SQL conditions.

TPC-H q11, q14 and q20 state row caps from the specification's largest scale factor. Each query still short of proved or verified SQL says why in its TOML, with the issue that would close it: SUMs bounded by row caps (#470), RANK over a ROLLUP (#471), keys through a FULL JOIN (#472) and ROW_NUMBER filters projected past their ties (#473).

### The SQL written for DuckDB is proved to return the reference's rows or raise

`Rel.duckdb_shim_sound` (`core/Sverify/Core/Profile.lean`) proves that DuckDB,
running the SQL sverify writes, returns `Rel.eval`'s rows or raises, for any
plan, with no contract needed (#185). Engine profiles state what DuckDB
computes for each function, and where it differs from the reference the
written SQL compensates ([engine profiles](../docs/engine-profiles.md)). The
query catalogue records, for each benchmark query, whether it is verified SQL
on DuckDB (`verified_sql` in [`catalogue/INDEX.md`](../catalogue/INDEX.md),
#229).

### Plans with `NOT IN` subqueries and decimals are written

A plan with DECIMAL arithmetic is written for the engines only if it reads
back as the same plan. A `NOT IN (subquery)`, or a `CASE` of several
branches, grew on every reading, so such a plan stopped at "this decimal
arithmetic cannot be written for the engines yet" (#238, TPC-H Q16's
shape). It is written now.

### `AVG` of a DECIMAL as a double

DuckDB SQL that averages a DECIMAL column, such as TPC-H Q1's
`avg(l_quantity)`, is now verified. DuckDB returns a DOUBLE, and so does
the plan: the exact sum, converted to a double, divided by the count. NULL
without values. Over windows it is still refused.

### Plans with decimals and a negated double are written

A plan with DECIMAL arithmetic is written for the engines only if it reads
back as the same plan. Negating a double, or taking its `ABS`, broke that,
so such plans (TPC-DS q89, for one) stopped at "this decimal arithmetic
cannot be written for the engines yet". They are written now.

### The SQL lift reads dates and timestamps

The SQL lift now reads dates and timestamps (#240): `EXTRACT`, `date_part`,
`year()` and its kin, `DATE - DATE`, `datediff('day', …)`, `date_trunc` of
a date, and a date or timestamp plus or minus a constant interval. Adding
months clamps to the month's last day, as in DuckDB. DuckDB types
`DATE ± INTERVAL` and `date_trunc` of a date as TIMESTAMPs. They compare
exactly with dates, but as an output column or next to a timestamp column
they need a cast of a date column to a timestamp the model lacks yet, and
are refused.

### The SQL lift reads GROUPING SETS, ROLLUP and CUBE

The SQL lift now reads `GROUP BY` with `GROUPING SETS`, `ROLLUP` and `CUBE`, alone or next to plain keys, and `GROUPING(…)` in the select list, HAVING, ORDER BY and window functions (#240). Each grouping set becomes its own aggregate, with NULL for the keys the set leaves out and the value of each `GROUPING(…)` as a constant. The aggregates are joined with `UNION ALL`, as DuckDB computes them. On empty input, the empty set's grand-total row is kept.

Two fixes came with it:
- A window function's `PARTITION BY` and `ORDER BY` may now be expressions, not only columns. The plan computes them as columns first, since the model reads them as columns.
- In an `ORDER BY` expression, a bare name is the output column of that name, as in DuckDB. For example, `ORDER BY CASE WHEN s > 0 THEN customer END` where `s` is an alias.

TPC-DS q27 and q36 now pass: 51 of 54 benchmark queries agree.

### The SQL lift refuses joins it would have read wrongly

The sqllogictest replay found queries the SQL lift read wrongly (#240). It now refuses them instead:
- **`ASOF JOIN` and `POSITIONAL JOIN`:** the lift read these as the inner join of their `ON`, or as a cross join. An ASOF join keeps each left row's latest match; a POSITIONAL join pairs rows by position.
- **`t.*` with `JOIN … USING`:** SQLGlot leaves the `USING` columns out of the right table's `t.*`, where DuckDB keeps them. `SELECT *` and listed columns still work.
- **Ordering comparisons (`<`, `<=`, `>`, `>=`) of structs:** DuckDB orders them field by field, with NULLs last, and the model's order differs. Lists still compare as DuckDB's, and equality still works.

Other queries the replay found read wrongly are refused or fixed too:
- **Clauses SQLGlot attaches to a table:** `TABLESAMPLE`, `PIVOT`, and the comma joins of a FROM-first query (`FROM a, b SELECT …`) are now refused. The lift used to read only the table and drop them.
- **Numbers with an underscore not between two digits** (`1__2`, `1._5`): DuckDB reads such an underscore as the start of an alias, SQLGlot as a digit separator (upstream/LEDGER.md SG-4). These are refused.
- **A constant that doesn't fit its cast's type** (`200::TINYINT`, `12.5::DECIMAL(2,1)`): the lift now writes the cast instead of an out-of-range literal. A string read as a decimal is read exactly, so `'1e38'::DECIMAL(38,0)` no longer goes through a double.
- **INTERVAL output columns:** these are refused, because the model holds intervals as microseconds while DuckDB keeps months and days apart.
- **Casts to the `NULL` type:** refused.

### The SQL lift reads numeric functions, DISTINCT and FILTER in aggregates

The SQL lift now reads (#240):
- **Numbers:** `power` (`**`, `pow`), `abs`, `round`, `floor`, `ceil`, `sign`, `isnan`, `greatest`, `least`, `nullif`, and `sqrt`, `exp`, `ln`, `log`, `log2`, `log10`, `sin`, `cos`, `tan`, `asin`, `acos`, `atan`.
- **Comparisons:** `IS [NOT] DISTINCT FROM`.
- **Aggregates:** `DISTINCT` in every aggregate, and `FILTER (WHERE …)`.

They have DuckDB's meanings:
- `power` and the elementary functions compute in doubles;
- `log(x)` is base 10;
- `greatest` and `least` leave NULLs out;
- `sign` is a TINYINT, 0 for NaN;
- `isnan(NULL)` is NULL.

Outside their domain (`sqrt(-1)`, `ln(0)`), DuckDB gives NaN or `-inf`. The plan states that preference and then `ERROR`, the reference's, which the model takes, so `verify` reports such rows as possible errors.

### The SQL lift reads strings

The SQL lift now reads strings (#240): `length`, `substring`/`substr` (from
1; a negative start counts from the end), `trim`/`ltrim`/`rtrim` (spaces,
or the characters given), `strpos`/`instr`/`position`, `contains`,
`starts_with`, `ends_with`, `prefix`, `suffix`, `LIKE`/`ILIKE` and their
`NOT`, `||`, `concat` (which leaves NULLs out), `replace`, `repeat`, `left`,
`upper` and `lower`. A LIKE pattern must be a constant without a backslash:
DuckDB's LIKE has no escape character, and the model's has one. `reverse`
is refused, because DuckDB reverses grapheme clusters.

### The SQL lift reads CTEs, subqueries and more joins

The SQL lift now reads (#240):
- **CTEs:** non-recursive `WITH`, inlined where each is read; a later CTE may read an earlier one.
- **Uncorrelated subqueries:** a scalar subquery (the checker must prove it has at most one row: an aggregate without groups, or `LIMIT 1`), `x [NOT] IN (SELECT …)` with SQL's rules for NULLs, and `EXISTS (…)`.
- **More joins:** `SEMI`, `ANTI`, `RIGHT` and `FULL` joins.

A subquery that reads a column of the query around it (a correlated subquery) is refused, saying so; write it as a join, or as a `SEMI` or `ANTI` join.

### The SQL lift reads window functions

The SQL lift now reads window functions (#240):
- **Ranking:** `row_number`, `rank`, `dense_rank`, `percent_rank`, `cume_dist` and `ntile`.
- **Values:** `lag` and `lead` (a constant offset, and a default), `first_value`, `last_value` and `nth_value`.
- **Aggregates:** `sum`, `avg`, `count`, `min` and `max` over a window, including windows over a query's aggregates (`rank() OVER (ORDER BY sum(x))`).
- **Frames:** `ROWS` and `RANGE` frames with integer offsets, and DuckDB's default frame: to the current row and its peers with an `ORDER BY`, the whole partition without.

`ntile` is DuckDB's, the SQL standard's buckets: 6 rows in 4 tiles are 1 1 2 2 3 4. The lift writes it from `row_number` and `count`, because the model's own `ntile` is DataFusion's. Named windows (`WINDOW w AS …`), `GROUPS` frames, `EXCLUDE`, `IGNORE NULLS` and `DISTINCT` in a window are refused.

### `NTILE` deals out buckets as SQL does

`NTILE(k)` now follows the SQL standard, as DuckDB, Spark and Snowflake
compute it: the first `n % k` buckets hold one row more. It used to follow
DataFusion's formula, which spreads the larger buckets out (`ntile(4)` of
10 rows gave `1 1 1 2 2 3 3 3 4 4`; now `1 1 1 2 2 2 3 3 4 4`). DataFusion
is refused for `NTILE` for now. `verify` still proves `1 ≤ NTILE ≤` the
row's number.

### The DuckDB replay's ledgers come from the SQL lift

`characterization/duckdb/*.json` now record the sqllogictest replay through the SQL lift on `main`, with #338's fixes (#240). Over 121 areas and 46,283 queries: 8,449 agree, 265 disagree, 22,931 refused, 14,638 skipped. The README's summary table is regenerated.

The replay itself:
- logs queries slower than 10 s;
- writes its summary table again: it no longer fails on `probes.json`.

Two lift regressions from #338 are fixed:
- A string read as a decimal rounds half away from zero past the scale, as DuckDB does, instead of being refused.
- A double constant is folded into a decimal where the decimal holds it exactly (`1e1::DECIMAL(38,0)`).

### `AVG` of a DECIMAL over a window as a double

`avg(d) OVER (...)` of a DECIMAL column in DuckDB SQL is now verified, as a
DOUBLE the way DuckDB types it, and arithmetic with it is in doubles (as in
TPC-DS q89's `sum_sales - avg_monthly_sales`).

### DuckDB's SQL writes the proved lowering

Where DuckDB computes a function differently from the reference, the SQL
sverify writes for DuckDB is now the template the Lean build generated and
proved (`substrait-check --lowering-table`, read by `sverify.sql.lowering`):
the guards for NaN and ±inf, the elementary functions' domains, division and
`%` by zero, `MIN % -1`, `<<`, and `overflow` = `SILENT` or `SATURATE`. The
hand-written versions in `sverify.sql.duckdb` are gone. Polars no longer
raises on a shift of NULL by an out-of-range amount, which the reference
leaves NULL (#241).

### Integer overflow can wrap around or clamp when a plan asks

A plan may now set `overflow` to `SILENT` (wrap around) or `SATURATE` (clamp)
on integer `add`, `subtract`, `multiply` and `negate`, at the declared width
(`i8` to `i64`); before, these were refused (#255). Nothing raises for them,
so `verify` reports no overflow. DuckDB runs them in 128-bit arithmetic, with
templates the Lean lowering generator found and proved (`SATURATE`) or a
hand-written, proved schema (`SILENT`); the other engines refuse them for now
([#241](https://github.com/AlexanderNenninger/substrait-lean/issues/241)).

### DuckDB's functions probed for the options they implement

`substrait-check --outcomes` evaluates each row of a projection over `VALUES`
under the reference and prints the value or the error raised. The maintainer
tool `python -m sverify_dev.probe` uses it to run DuckDB's arithmetic and
elementary functions on edge cases under every combination of
`error_on_division_by_zero` and `ieee_floating_point_ops`, and to keep the
Substrait options whose outcomes match
(`characterization/duckdb/probes.json`, FACTS R15). It corrected two facts:
double division by zero is IEEE under DuckDB's defaults, and `MIN % -1`
raises (#242).

### DuckDB's profile says what DuckDB computes, and the lowering compensates

`Profile.duckdb` now states DuckDB 2.0's behaviour where the probes found it
differs from the reference: NaN for operations on doubles that have no value
(`∞ - ∞`, `0 · ∞`, `∞ / ∞`, `sqrt(-1)`), `-∞` for a logarithm of 0, IEEE
division by zero for doubles (`ieee_floating_point_ops`, a new setting),
`atan2(0, 0) = 0`, `MIN % -1` raising, and the shifts. The generated lowering
to DuckDB guards each of them, every guard proved by the kernel, and
`Rel.duckdb_sound` is restated for DuckDB's IEEE mode, with the SQL printer
trusted for `MIN % -1` and `<<`, which it writes out. The lowering generator
keeps its results in `SubstraitLean/LoweringCache.lean`
(`substrait-check --lowering-cache`), so builds try each known template first
(#242).

### Engine facts as JSON documents, with provenance

What DuckDB does, judged against the reference semantics, is now one JSON
document per finding in `characterization/duckdb/facts/`, in the format of
`characterization/fact.schema.json`: the engine version checked, what the
engine and the reference do, a status, and each check's date, method, tool
and evidence (DuckDB's tests at their commit, the replay ledgers, the probe
verdicts of `probes.json`). DataFusion 51's findings from the replay are in
`characterization/datafusion/facts/`. `characterization/<engine>/FACTS.md`
is generated from them by `python -m sverify_dev.facts --write`.

### Inferred bounds against overflow

Contracts no longer have to state the bounds that rule out integer overflow
(#244). For `amount * 2` on a `BIGINT`, sverify infers `_.amount < 2**62`,
proves the contract with it, and treats it as a precondition: it is checked
on the data at call time and on every refresh, or proved from Delta and
Iceberg file statistics, and reports list it as inferred. The inference
covers `+`, `-` and `*` with constants or bounded columns, negation, `abs`,
narrow integers and timestamp truncation (#379), through projections,
filters, joins and `MIN`/`MAX`. Lean proves the contract again with the
inferred bounds, so a wrong inference only fails the proof. Where no single
bound exists (the product of two columns, a `SUM`, a value from another
contracted transformation), the report's `Issue.hint` suggests one.
`@sv.transform(infer=False)` and `sv.verify(..., infer=False)` require
explicit bounds.

### Inferred preconditions for more runtime errors

Sverify now infers preconditions for runtime errors besides integer
overflow, as #244 does for overflow. Each is the weakest per-column
condition, marked "(inferred)", checked on the data or proved from metadata,
and switched off by `infer=False`:
- division and remainder by zero: `(_.b != 0)`;
- domain errors: `sqrt`, logarithms, `asin`/`acos`, a fractional power;
- casts out of range: to narrower integers, and from doubles to `BIGINT`;
- `repeat` counts;
- decimal precision of `+`, `-` and `*`;
- date arithmetic.

Where no single bound exists (`∞ / ∞`, `substring` offsets counted from
either end, the sum of two unbounded decimals), the hint suggests one and
nothing is assumed ([docs/how-to-bounds.md](how-to-bounds.md#inferred-bounds)).

### Suggested preconditions for unproved postconditions

An unproved postcondition that compares a value with a constant now comes
with the precondition on the inputs under which it holds: `_.doubled <= 100`
with `doubled = qty * 2` reports "would hold with `(_.qty < 51)` in the
requires of 'items'". Sverify proves each suggestion before showing it and
never assumes one. `CheckedCondition.suggested` and `Report.suggestions`
carry them as code, for editors and language servers (#291).

### Decimals in reports keep their scale

`verify`'s "known about the output" showed a decimal column's bound as its
internal unscaled integer: TPC-H Q6's `revenue` read "an integer ≥ 450000".
It now reads "a decimal(38, 4) ≥ 45.0000", with the column's type (#250).

### Dates: the reference's own range

Date arithmetic is now checked against the reference's dates, the SQL
standard's 0001-01-01 to 9999-12-31, instead of the (much wider) range
DataFusion computes. Adding days or months that leaves them raises "outside
the reference's dates" on every engine, and `verify` reports it. With
constant operands, such as TPC-H Q6's `DATE '1994-01-01' + INTERVAL 1 YEAR`,
the written SQL no longer carries a range check at all (#251).

### More divisors proved non-zero

`verify` now proves a divisor non-zero from more preconditions:
`(b < 0) | (b > 0)`, `(b != 0) | b.isnull()`, and a product `b * c` of
factors each known to be non-zero. Each needed a guard before.

### What DuckDB SQL lifts to is generated and proved

The Lean build now generates, for DuckDB's `/` (of integers and of doubles),
`%` of doubles, `log`, `sign`, `greatest` and `least` (which skip NULLs) and
casts between BIGINT and DOUBLE, and the aggregate `avg` of BIGINTs, the Substrait expression each lifts to under
`semantics="duckdb"` and `"reference"`, and proves it means what DuckDB's
function means (`SubstraitLean/DuckDBSQL.lean`, `LiftSearch.lean`). With
DuckDB's semantics, `±∞` and NaN results are stated exactly, as guarded
constants: `log(0)` is `-∞`, `x % 0.0` is NaN. `substrait-check --lift-table`
prints the table as JSON, for the SQL lift to read; a function the model
cannot state is listed as refused, with the reason (DuckDB's `CAST` of a double
to an integer rounds half to even)
([#268](https://github.com/AlexanderNenninger/substrait-lean/issues/268)).

DuckDB's `avg` of integers sums them exactly before dividing; with DuckDB's
semantics it now lifts to `CAST(sum(x) AS DOUBLE) / count(x)`, proved equal,
where Substrait's `avg` of doubles would round as it sums (values beyond 2⁵³).

### DuckDB's elementary functions and power lift exactly, and the lift has a cache

With `semantics="duckdb"`, `sqrt`, `exp`, `ln`, `log`/`log10`, `log2`, the
trigonometric functions and `power` now lift to what DuckDB computes, NaN and
`±∞` included (`sqrt(-1)` and `asin(2)` are NaN, `ln(0)` is `-∞`, a negative
base to a fractional power is NaN), each proved
([#268](https://github.com/AlexanderNenninger/substrait-lean/issues/268)). The
lift generator keeps a cache of the templates it found
(`SubstraitLean/LiftCache.lean`, regenerated with `substrait-check
--lift-cache`), tried first on the next build: a build with the cache takes
15 s where a search from scratch takes about 3 minutes. A template the search
does not reach can be seeded by hand there; it is still proved by the kernel.

### The SQL lift reads Lean's generated DuckDB lift table

With `semantics="duckdb"`, the SQL lift now writes what Lean's generated lift table says for each construct it covers (#268): `/`, `%` of doubles, `log`, `sign`, `greatest` and `least`, casts between BIGINT and DOUBLE, and `avg` of integers. Lean generates each entry and proves it means what DuckDB computes. `substrait-check --lift-table` exports the table, and the lift reads it from the checker sverify ships with.

The entries state NaN and ±inf exactly, as DuckDB computes them, instead of refusing them or raising:
- `%` of doubles is no longer refused: by zero, or of an infinity, it is NaN.
- `log(0)` is `-inf`, and `log` of a negative is NaN.
- `inf / inf` is NaN.

A contract that NaN or an infinity would break fails to prove, and one they can't break still proves. `avg` of integers is the exact sum divided by the count, in doubles, as DuckDB computes it.

The other constructs keep their hand-written rules until their entries are generated. The reference semantics is unchanged.

### Decimals

`DECIMAL(p, s)` columns, literals and arithmetic are verified, in Ibis and in
SQL (#27, #67). The reference computes them exactly: `+` and `-` at the
larger scale, `*` at the sum of the scales, and an overflow of the precision
is an error, which `verify` rules out from the columns' declared precision.
Casts to a smaller scale round half away from zero, to an integer truncate,
and to and from doubles round once. `SUM`, `MIN`, `MAX` and `AVG` work in
groups and windows; `AVG` is `DECIMAL(p + 4, s + 4)`, rounded half away from
zero. Division of decimals is refused. DuckDB runs decimal plans and
compensates where its own types or rounding differ
([engine profiles](../docs/engine-profiles.md)); Polars, Spark and Snowflake
refuse them for now.

### Chapter 16 of the tour folded into chapter 17

The tour's appendix on DataFusion's quirks (`16_datafusion_semantics.py`)
described DataFusion as the SQL frontend it no longer is (#211). Its parts
that still matter now live in chapter 17 (`17_backend_semantics.py`), as a
new section 8 on DataFusion as a backend: when DataFusion evaluates an
expression (E1–E5), and the soundness gaps found while sverify planned SQL
with DataFusion (D1–D11), each re-checked live against `verify` and the
model and ranked most severe first. Most of those gaps closed with the lift;
what remains is that DataFusion wraps integer overflow silently where the
model raises, which `verify` reports as `may fail: overflow`.
`catalogue/pitfalls.toml`'s `quirks` now name chapter 17's entries.

### DuckDB is the test oracle; the docs describe SQL as DuckDB SQL

The tests check the reference model and the engines against DuckDB, the Tier 1
engine, wherever they used to run raw SQL or Ibis's SQL on DataFusion as an
oracle. DataFusion keeps the tests about it as a backend: checked plans
running on it, and the native behaviours that motivate a refusal.
`sverify.engine.run_sql` (internal) is gone. Raw DuckDB SQL over a
connection's tables is `sverify.testing.duckdb_sql`, and an Ibis expression's
own DuckDB SQL is `sverify.testing.duckdb_ibis`. The coverage harness's
`DATAFUSION_SQL` and `NO_DATAFUSION_SQL` are replaced by one list,
`NO_DUCKDB_SQL`: the cases where DuckDB's own SQL computes something other
than the plan. `sverify.testing.parse_row` is private now (`parse_rows`
stays). The README, `python/README.md`, `docs/reference-semantics.md`, the
tour's chapters 12 and 14 and the agent skills describe SQL as DuckDB SQL,
read by sverify's lift with `semantics="duckdb"` or `"reference"`, and
DataFusion as an optional backend.

### Bounded state for time buckets: `arrives_within` and retention by watermark

`sv.arrives_within("ts", hours=2)` in `requires` bounds how late a source's
rows arrive. It is checked on every batch at refresh: a row before the
watermark (the largest `ts` seen minus the lateness), or a NULL, rejects the
batch. A node that aggregates by `ts.truncate(...)` or `ts.bucket(...)` then
drops the buckets that end at or before the watermark from its state once its
sink has written them, and keeps at most `⌈lateness / width⌉ + 1` open. Lean
proves that a final bucket's delta is empty for every admissible batch and the
bound (`SubstraitLean/Retention.lean`). The refresh report gives the open and
retired buckets and the bound. `DeltaSink` keeps the retired buckets
(`Sink.keeps_retired`); with other sinks the node keeps every bucket (#294).

### The last of DataFusion's SQL path is gone

sverify no longer monkey-patches Ibis's DataFusion SQL compiler: the two
patches (sub-second interval literals, integer `//`) changed Ibis for every
user of Ibis-on-DataFusion and served only the internal
`sverify.engine.to_sql`, which is removed as well. The one `to_sql` left is
`sverify.engines.to_sql`, which writes SQL from a checked plan. The query
catalogue runs each query on DuckDB itself rather than DataFusion
(`status.json` records it as `native`), and no longer asks DataFusion's SQL
planner whether a query plans.

### Integer division overflow at narrow widths

`MIN // -1` at TINYINT, SMALLINT and INTEGER (`-128 // -1` is 128, which a
TINYINT cannot hold) is now reported as an overflow, as it already was for
BIGINT, and the plans sverify writes raise there, as DuckDB does (#334).
Integer division at a narrow width is now checked at that width, like `+`,
`-`, `*` and negation. The sqllogictest replay also sees `verify`'s warnings
for queries that read no table, such as `SELECT 7 // 0` (#333): `verify`
reported those all along, but the replay's check went through
`sverify.sql`, which refuses such queries.

### `round(x, d)` at every number of digits

`round(x, d)` of a double now means what DuckDB computes for every `d`
(#335): below zero it divides by an exact power of ten and multiplies back,
so `round(42.0, -1000)` is 0, not NaN, and `round(521924.889, -5)` is
`500000.0`, not `499999.99999999994`. A result that would not be finite
falls back to 0 (for `d < 0`) or to `x` (for `d ≥ 0`). The plans sverify
writes now include `round` with digits for a double literal, which they
refused before ("unsupported function round/2"). DataFusion rounds
otherwise, so it refuses `round(x, d)` until #271.

### `substring` out of range is an error, and strings have fewer than 2³² characters

- The size hypothesis for strings is now 2³² characters (it was 2⁶²); relations
  a window reads keep 2⁶² rows (#336).
- `substring` with an offset outside `[-2³², 2³²)` or a length of `2³²` or more
  is an error in the reference semantics, as DuckDB raises. `verify` reports it
  as a domain error unless the offset's bounds rule it out, for columns and
  constants alike, and the written plans raise there on DuckDB and Polars. The
  lift no longer refuses such constants.

### GREATEST and LEAST check in linear time

`GREATEST(a, b, c, …)` and `LEAST(…)` used to be read as a chain of conditionals, each of which copied the one before. With ten arguments, the checker ran for minutes, and a plan written back held thousands of copies of each argument (#340). They're now one operation per pair, `BinFn.greatest`/`least`, which `Expr.eval_greatest` proves is the conditional it replaces. Thirty arguments check in well under a second.

The contract checker keeps its precision. `GREATEST(x, 0)` is still known to be at least 0, and Ibis's `clip` to stay within its bounds; `pickAbs` is proved sound. Written plans carry `greatest`/`least` as single calls, run natively:
- DuckDB, Spark and DataFusion: their own `GREATEST`/`LEAST`, which skip NULLs;
- Snowflake: `GREATEST_IGNORE_NULLS`;
- Polars: the same comparison as before, now one step per pair.

Greatest and least of lists are written as the conditional, as before.

### Set operations in SQL

DuckDB SQL with `UNION`, `EXCEPT` and `INTERSECT`, each with or without `ALL`,
now verifies, in subqueries and CTEs too, with `ORDER BY` and `LIMIT` over the
whole operation (#344). The branches meet at DuckDB's common column types, and
take the first branch's names. NULLs count as equal, and with `ALL`, `m` and
`n` copies of a row leave `min(m, n)` (`INTERSECT ALL`) or `max(m − n, 0)`
(`EXCEPT ALL`), as in DuckDB. DuckDB's `TABLE t` shorthand, which SQLGlot does
not parse, is written out as `SELECT * FROM t` first. In the sqllogictest
replay, the `setops` area went from 18 agreeing queries to 79, none disagreeing.
`UNION BY NAME` is still refused.

### Windows over every column are deterministic

A window partitioned by every column of its input, such as
`ROW_NUMBER() OVER (PARTITION BY` every column`)`, is now reported as
deterministic without a key. Rows tied in such a partition are equal, so how
an engine breaks the ties cannot change the result (`window_allColumns`,
proved). So `INTERSECT ALL` and `EXCEPT ALL`, which number the copies of each
row this way, are deterministic too, with or without keys on their inputs.

### Lists in DuckDB SQL: literals, indexing, UNNEST

The SQL lift reads DuckDB's list literals (`[1, 2, 3]`, nested ones too),
`l[i]` with a constant index (from 1, from the end for a negative `i`, NULL for
`0` and out of range), and `UNNEST(l)` in the select list (one row per
element, none for a NULL or empty list) (#348). Lean's results match DuckDB's.
DuckDB's SQL writer has no lists yet (#94), so these plans are checked against
DuckDB's own result but not run back; the sqllogictest ledgers now count such
agreements apart ("Oracle A only"). Lists of computed elements, of DECIMALs,
slices and an untyped `[]` are refused with a reason.

### Contracts on rollups: `MIN`, `MAX` and `AVG` of a group

More of a rollup's contract is proved before any data runs.

- `MIN` and `MAX` of doubles are accepted (#371). DuckDB orders doubles as
  the reference does, `-∞ < … < +∞ < NaN`; Polars and DataFusion refuse them
  until #271.
- `MIN`, `MAX`, `AVG` and `SUM` of a column that is never NULL, over a group
  without a filter, are never NULL (#372).
- `MIN ≤ MAX` for measures of the same values on one group, and an integer
  `AVG` with an integer result lies between them (#372).
- A decimal `AVG` and an integer `AVG` with an integer result lie within their
  values' bounds (#237). TPC-H Q17's `0.2 * avg_qty` is now proved not to
  overflow.
- A conversion of integers to doubles keeps their bounds: `CAST(x AS DOUBLE)`
  of `x` in `[0, 1000]` is in `[0.0, 1000.0]`.

An `AVG` of doubles, including the mean of integers as a double, rounds and
can step past its values (the mean of three `0.1` is `0.10000000000000002`),
so it gets no bound from its inputs here. Error bounds for it come with #85.

### Runtime-checked postconditions on nodes

`on_unproved="runtime"` now works on nodes built from sources (#373). The
postconditions Lean could not prove are checked at every refresh, on the full
result the first time and then on the rows each batch inserts (keys on the
new state), before the sink commits. A violation raises `PostconditionError`
and the refresh writes nothing. Before, building such a node raised
`VerificationError`. The transform's report marks these postconditions as
checked on data (`CheckedCondition.checked`), and the refresh report lists
them as `ensures` lines next to the preconditions. Downstream transforms
assume only proved postconditions, so a node with checked ones is stored with
`.write` before another transform reads it. An incremental view of an eager
result checks them on every batch too.

### Custom sources resume from the cursor their sink recorded

A sink now records the cursor of each source next to its version
(`Contract.cursors`). A `sverify.io.Source` that implements
`restore(cursor)`, the whole table as of a recorded cursor, starts there
after a restart: the stored nodes resume from their sinks, the first
refresh reads only what is new since, and the sink writes that change.
`from_query`, `from_files` and `FlightSource` implement it. A source without `restore`, or
whose cursor is gone (`restore` returns None), is read in full again and
written once, as before. `Source.snapshot` also serves the versions whose
batches the source still keeps (#374).

### Arrow Flight sources

`sverify.io.flight.FlightSource` reads a table of a numbered batch log on an
Arrow Flight server: each refresh streams the batches after the last one
read, registers them with the engine without a copy, and reads the batches
the server dropped past its retention as deletes. `FlightLog` is a small
in-memory server for that log, and the [guide](tasks.md) documents the
protocol for other servers. `pip install 'sverify[flight]'` (#375).

### A source with `schema=` proves contracts without reading

`Source.schema()` returns the schema given as `schema=` without reading the
source, so building a node proves the transform's contract whatever the state
of the source, and the first read happens at the first refresh (#376).

### Delta sinks maintain their tables and resume past maintenance

`DeltaSink` takes `checkpoint_interval`, `log_retention`, `compact_every`
and `vacuum_retention`, and `DeltaSink.maintain()` compacts and vacuums by
hand. The maintenance commits carry the contract of the sink's last commit.
A restarted job now resumes from a table whose commits after the sink's
last one change no rows: `OPTIMIZE`, `VACUUM`, property and constraint
changes, by `maintain` or another writer. It used to recompute the node and
overwrite the table. An Iceberg sink resumes past `replace` snapshots
likewise (#377).

delta-rs 1.6.6 hangs in `history()` and `set_table_properties()` against an
S3 server in the same Python process, such as moto's `ThreadedMotoServer`
(`upstream/LEDGER.md` DL-1). Run moto as its own process.

### One-line refresh summaries

`Refresh.summary()` gives one line per node for the log of a job that
refreshes often, such as "paid: orders@v1→v2, Δ trusted (change feed),
requires checked on 1 row(s) (3 proved from metadata), merge v3: +1 −0"
(#378). Postconditions a node checks on its output (`on_unproved="runtime"`)
show as "2 ensures checked on data", and a node's time buckets (#294) as
"bucket: 3/3 bucket(s) open, 1 retired". `str(refresh)` keeps the full report. A node's line becomes its full
entry when the refresh did something notable (`StageRefresh.notable`): its
first refresh, a source recomputed without a change feed, a schema change
(`SourceRefresh.schema`), or a sink overwriting its table.

### Overflow hints name the bound to add

A report's overflow hints now name the column and propose bounds (#379),
in `Report.hints` and as `hint:` lines. A truncated or binned timestamp or
date gets a lower and an upper bound on its column, such as
`_.ts >= datetime(2000, 1, 1)` and `_.ts < datetime(2100, 1, 1)`, which clear
the overflow. An integer `SUM` that is checked while the job runs gets the
range Lean knows for the column it adds up and the largest group whose sum
then fits 64 bits, or, for an unbounded column, a bound to add and the group
size it allows. No contract can state a group's size, so the hint says so.
The general hint stays for overflows the new ones do not cover.

### GREATEST and LEAST of date and timestamp constants run as dates again

`LEAST(DATE '1992-01-01', DATE '1991-01-01')` and its timestamp counterpart returned the integer code of the result on DuckDB (`7670`, `662693025000000`), whenever every argument was a constant (#381, a regression of #355). The plan Lean writes back now writes two constants in the call's own kind, as it does elsewhere, so they are dates and timestamps to the engines. Lean's own results were right throughout.

### TIME constants, substring ranges and retention under a projection

- `TIME '13:45:21'`, `CAST('…' AS TIME)` and a string compared with a `TIME`
  column now lift to a TIME literal, so queries that compare a `TIME` column
  with a constant verify. Constants DuckDB raises on, and `24:00:00`, are
  refused (#386).
- `substring` with a constant offset outside [-2³², 2³²) or a constant
  length of 2³² or more is refused: DuckDB raises there, and the model has
  no such error yet (#336).
- Retention engages for an aggregate under a filter or a projection, such as
  a per-mille-to-percent `select` after the `aggregate` (#394).

### `arrives_within` lets a source's own retention through

A delete before the watermark no longer rejects the batch when its row is in
a bucket every retiring view has made final: it is the source's own
retention, such as a `FlightSource` floor or a Delta `VACUUM`. The views and
their sinks keep those buckets, and the report counts the expired rows. Lean
proves the result is the full recompute over the rows the source received
(`Retention.expiry_sound`). A delete before the watermark in a bucket that is
still open rejects the batch (#395).

### Clearer contracts API and messages

- A `requires` key that names no input raises a `ValueError` naming the key,
  the inputs and a close match, where it raised a bare `KeyError`. A
  transformation with one input takes a plain list,
  `requires=[_.amount >= 0]` (#408).
- `@sv.transform(infer=False)` turns off bound inference, as on `sv.verify`.
  `strict=True` still works and warns that it is deprecated (#409).
- `sv.references("cust", to=customers.id)` names the referenced column with
  an Ibis column or a `(table, column)` pair. The positional form
  `references(col, table, other)` warns that it is deprecated (#412).
- `Connection.datafusion` is deprecated: the DataFusion session is an
  internal of the DataFusion engine (#413).
- Refusals give their reason in terms of the reference semantics, with the
  issue to follow and a workaround, and no longer cite DataFusion's
  behaviour (#410).
- An unproved condition says why in words: "it may be FALSE on some rows",
  and where it may be NULL, how to declare the column NOT NULL. This
  replaces "(it is TRUE or FALSE)"; `CheckedCondition.why` has the text
  (#176).

### The reference semantics is the default everywhere

Breaking: `sv.sql(query)` now uses sverify's reference semantics by default,
as `sv.verify` and `@sv.transform` do; DuckDB's semantics (NaN and ±inf as
DuckDB computes them) is an explicit opt-in, `semantics="duckdb"` (#411).
Write `semantics="duckdb"` on `sv.sql` calls that relied on the old default.
SQL transformations and SQL conditions in `sv.verify` and `@sv.transform`
were lifted with DuckDB's semantics too, and now follow the new `semantics=`
parameter of each, which defaults to the reference. `Report.semantics`, and a
`semantics:` line in the printed report, say which semantics a check used.

### Narrow arithmetic on constants keeps its width

In `(10::TINYINT * 10::TINYINT) * x`, the parser treated the inner product as
a 64-bit value because it reads no column, so the outer multiplication was
not checked at 8 bits: `verify` missed the overflow and the written plan
returned 1000 where DuckDB raises. A call's declared output type now gives its
width (#419), as a column's does, at TINYINT, SMALLINT and INTEGER and for
`+`, `-`, `*`, negation and division.

### Inferred bounds on eager tables

`@sv.transform` on an eager table (an `ibis.memtable`, or any plain Ibis
expression that is not a contracted result) now infers the bounds that rule
out overflow, checks them on the table's data, and proves the contract, as
`sv.verify` does. Hints name the bound as a `requires` of the parameter
([#430](https://github.com/AlexanderNenninger/substrait-lean/issues/430)).

### Fixed: `avg` of a nullable integer under `semantics="duckdb"`

An `avg` of an integer column that may be NULL failed its proof with
"division by zero", because DuckDB's `avg` is lifted as the sum divided by
the count, and the count of a group whose values are all NULL is 0. The lift
now states that such a group's average is NULL, as DuckDB returns it, so
nothing can fail (#434).

### Fixed: reports on a DATE beyond the year 9999

A transformation with a DATE column whose range passes Python's limits, such
as `CAST(ts AS DATE)` of a TIMESTAMP, raised `OverflowError` while describing
its facts. Bounds outside the years 1 to 9999 now go without saying: the
column is "any date" (#435).

### A transformation with an `ibis.param` says how to bind it

A contracted transformation whose body uses an `ibis.param` failed with a
bare `KeyError` from Ibis. It now raises a `TypeError` naming the parameter:
transformations don't bind parameters yet (#354), so prove the expression
with `sv.verify(expr, params={param: value})` or write the values as
`ibis.literal(...)` (#440).

### Fixed: Ibis's DuckDB `create_table` failed on a fresh install

A fresh install resolved SQLGlot 30.18 or later, from which SQLGlot reads a
`DROP`'s names where Ibis 12 doesn't put them, so `con.create_table(...)` on
Ibis's DuckDB backend raised a DuckDB syntax error. sverify now requires
`sqlglot~=30.17.0` until Ibis follows
([upstream/bugs/SG-7.json](upstream/bugs/SG-7.json), #442).

### Fixed: SQL reports described timestamps and dates as integers

The facts of a SQL transformation described its timestamp and date columns
as "any integer", the model's codes for them. They now read as the same
columns written in Ibis do, "any timestamp" and "a date in [...]" (#452).

### Numeric functions: `sqrt`, logarithms, trigonometry, `sign`, bitwise operations

Ibis's `sqrt`, `exp`, `ln`, `log`, `log2`, `log10`, `sin`, `cos`, `tan`,
`asin`, `acos`, `atan`, `atan2`, `cot`, `degrees`, `radians`, `sign`,
`isinf`, `e` and `pi`, and the bitwise `&`, `|`, `^`, `~` and shifts, are
verified (#48). The functions compute as C's libm does, and contracts treat
their results as doubles. Outside a function's domain (`sqrt` of a negative,
the logarithm of 0, `asin(2)`, `atan2(0, 0)`, a shift by more than 63) the
reference raises a domain error, which `verify` reports unless a filter or
`requires` rules it out: `t.filter(_.x > 0).select(_.x.ln())` is proved.
DuckDB and Polars run them all; Spark runs `sqrt` and the bitwise operations,
Snowflake `&`, `|` and `^`, and both refuse the rest.

### Regular expressions and digests

Ibis's `re_extract` and `re_replace` (DuckDB's `regexp_extract` and
`regexp_replace`, with or without the flag `'g'`) and `hexdigest('md5')` and
`hexdigest('sha256')` are verified on DuckDB (#50). Patterns must be
constants in the subset `Text.simpleRegex` accepts, which now includes
non-capturing groups `(?:…)`. Proofs treat these functions as black boxes,
but Lean evaluates them: regular expressions with RE2's leftmost-first
matching and DuckDB's edge cases (`''` where nothing matches, `\1` in the
replacement, empty matches), and the digests as lowercase hex. So
ClickBench Q28 and dbt's surrogate key now verify. DuckDB's `hash()` and
Ibis's URL parts (`host()`, …) are refused, and the other engines refuse
all of these until #271. The DuckDB SQL of `\b` in a pattern now raises on
non-ASCII text, as `\d`, `\w` and `\s` already did, since RE2 and Rust
disagree there.

### `any()` and `all()`

Ibis's `any()` and `all()` of booleans are now verified, as `MAX` and `MIN`
(`BOOL_OR` and `BOOL_AND`): NULLs are skipped, and a group without a
non-NULL value gives NULL (#53).

### Bit aggregates

`bit_and()`, `bit_or()` and `bit_xor()` of integers are verified: the
64-bit operation folded over the non-NULL values, NULL for a group without
one. They run on DuckDB, Polars, DataFusion, Spark (`BIT_AND`, …) and
Snowflake (`BITAND_AGG`, …) (#53).

### Covariance and correlation

Ibis's `cov()` and `corr()` (DuckDB's `COVAR_SAMP`, `COVAR_POP` and `CORR`)
are verified on DuckDB, grouped, with DuckDB's own algorithm (#54). `CORR`
is NULL for fewer than two pairs and where one side's values are all equal,
as the SQL standard says, rather than DuckDB's NaN, and an infinite value
raises, since a deviation from the mean would be NaN. The other engines refuse
them until #271.

### Variance and standard deviation

`var()` and `std()` of doubles and integers, of a sample or a population
(`how="pop"`), are verified on every engine (#54). Each engine uses its own
algorithm for now, so results may differ in the last bits, and a contract
can rely only on the value being a non-negative double, or NULL: for no
values, and for a sample of one value. A NaN passes through; an infinite
value raises, since its deviation from the mean would be NaN. Variances over
windows are refused.

### `distinct(on=)`, and `first()`/`last()` without an order

Ibis's `distinct(on=…)` and `first()`/`last()` without `order_by` (DuckDB's
`FIRST`/`LAST` with no `ORDER BY`) are now verified rather than refused
(#55). They take any row's value, so the report says the result is not
`deterministic`, and proves nothing about it, unless the grouping (`on`)
columns form a key. Each column is chosen on its own: `distinct(on="name")`
may keep `a` from one row and `b` from another, so a fact about every input
row, such as `a <= b`, need not hold of the result. They run on DuckDB for
now; the other engines refuse them until #271.

### `first()` and `last()` with an order

Ibis's `first(order_by=…)` and `last(order_by=…)` (DuckDB's `FIRST(x ORDER
BY …)`) are verified: the first or last non-NULL value in that order, NULL
without one (#55). Without `order_by` they are any row's value and stay
refused. Where rows tie in the order, the report says the result is not
`deterministic`, unless the grouping and order columns form a key. They run
on DuckDB for now; the other engines refuse them until #271.

### `group_concat()` with an order

Ibis's `group_concat(sep, order_by=…)` (DuckDB's `STRING_AGG(x, sep ORDER
BY …)`) is verified: the non-NULL strings in that order, joined by a constant
separator, and NULL without values (#55). Without `order_by` the order is
the engine's, so it stays refused. As for `first()` and `last()`, rows that
tie in the order make the report not `deterministic` unless the grouping and
order columns form a key. It runs on DuckDB for now; the other engines refuse
it until #271.

### `ibis.param` values for `verify`

`sverify.verify` takes `params={param: value}`, as Ibis's
`execute(params=...)` does, and binds each `ibis.param` to its value before
compiling (#58). The report is about the expression with those values, and
says so: `Report.params` lists them, and the report notes that its proofs
hold for those values only. A parameter left unbound is still refused, now
with a reason that says to pass `params`.

### Refusals say why

`random()`, `uuid()`, `now()`, `today()`, `typeof()`, `ibis.param` and
`try_cast` were refused with "X is not supported". The message now gives
the reason and what to do instead, for example to pass the time in as a
column or constant (#58).

### `try_cast()`

Ibis's `try_cast()` (Substrait's `failureBehavior: RETURN_NULL`, SQL's
`TRY_CAST`) is verified for a double to an integer and an integer to a
narrower integer (#58): NULL where `cast()` would raise, so `verify` reports
no "cast out of range" for it. A double still truncates toward zero, as the
reference's `cast()` does, where DuckDB's own `TRY_CAST` rounds. `TRY_CAST`
to a DECIMAL, of a DECIMAL to an integer, and of strings is refused. It runs
on DuckDB for now; the other engines refuse it until #271.

### Casts of rounded aggregates keep their bounds

With a row cap (`sv.max_rows`), a cast of a `SUM` or `AVG` of doubles keeps
the aggregate's proved error bound (#85, #223). `CAST(AVG(cpu) AS BIGINT)` of
`cpu` in `[0, 100]` is in `[0, 100]`, and `verify` no longer reports that the
cast may fail, nor a cast to a decimal that the bound keeps within its
precision. A `SUM` of integers cast to doubles carries each conversion's
rounding in its bounds.

### Contracts on `SUM` and `AVG` of doubles, up to rounding

Rollups of doubles get proved bounds (#85).

- `sv.max_rows(n)` caps an input's rows, checked on the data. With a cap, a
  `SUM` or `AVG` of doubles in `[lo, hi]` is bounded by the exact result's
  interval widened by the proved rounding error (`docs/float-bounds.md`).
- `sv.approx(cond)` states a postcondition up to that rounding:
  `sv.approx(_.cpu_avg <= 100)` is proved where `_.cpu_avg <= 100` is not,
  and runs as `_.cpu_avg <= 100.0001`. A report hints at it when an exact
  claim fails only by rounding.
- Signs are exact without a cap: a `SUM` or `AVG` of values `≥ 0` is `≥ 0`.

### Proved error bounds for floating-point aggregates

The `float-bounds/` package proves error bounds for `SUM`, `AVG`, `VAR_*`,
`STDDEV_*`, `COVAR_*` and `CORR` of doubles (#85), in the standard model of
rounding with its underflow term. A sum of `n` values is within
`γ n · Σ(|xᵢ| + 2⁻¹⁰²²)` of the exact one, sequentially or in shards; the
co-moment behind the variance family is within `64 · n² · u · B²` for each of
the two-pass, textbook and Welford/Chan algorithms (DuckDB's), so the bound
holds whatever an engine uses. See `docs/float-bounds.md`.

### Generic properties of statistical aggregates

`VAR_*`, `STDDEV_*`, `COVAR_*` and `CORR` now have proved generic properties
that any common algorithm keeps (#85): `NULL` where the reference says, a
variance `≥ 0`, the result within `(128 n² u B² + 12 n u B²) / d` of the
exact one, and `|CORR| ≤ 1 + ε` when both variances are bounded below. The
reference allows any result with them (`StatProps`), so DuckDB's Welford,
Polars' blockwise two-pass and the reference's own two-pass all agree with
it. Engine profiles can name a stricter algorithm (`Profile.statAlgo`).
A computed double's bound now carries through `CAST(x AS BIGINT)` with row
caps, and `SUM(CAST(x AS DOUBLE))` of integers gets the summation bound.
See "Statistical aggregates" in `docs/reference-semantics.md`.

### Statistical aggregates within bounds that scale with the spread

`VAR_*`, `STDDEV_*`, `COVAR_*` and `CORR` may now differ from the exact result
only by bounds that scale with the spread of the values (`StatProps`,
`docs/reference-semantics.md`). For `10⁶` values near `10⁶` that vary by about
`1`, the variance is within about `2 · 10⁻²`, where the earlier bound allowed
`1.4 · 10⁴`. The bounds are proved for two-pass and for DuckDB's algorithm;
the textbook formula `Σx² − (Σx)²/n` falls outside them.

### Variance bounds that scale with the spread

`float-bounds/` proves tighter variance bounds for three algorithms (#85):
two-pass, Lean's own, is within `8 n u S + 80 n² u² Σx²` of the exact sum of
squared deviations `S`, Welford's update within one thread within
`32 n u √(S Σx²) + 104 n² u² Σx²`, and DuckDB's parallel aggregation (Welford
in each thread, Chan's merge with a fused multiply-add) within
`148 n u √(S Σx²) + 3961 n² u² Σx²`. The covariance has the analogues, for
two-pass and for DuckDB's parallel aggregation, in `√(S_xx S_yy)`,
`√(Σx² S_yy)` and `√(Σy² S_xx)`. They stay useful for values far from zero
with a small spread, where the generic bound does not. The
standard model of rounding now states that a double rounds to itself.

### Lists run on DuckDB

Plans with lists now run on DuckDB as well as Polars (#94): list columns and
literals, list elements and `length`, `collect()` (ordered or not, NULLs
skipped) and `unnest`. The written SQL keeps Lean's order: each row's
elements come out in list order, and ties in a `collect` order fall to the
row order, so an order-dependent step above sees the same rows Lean does.
Snowflake and Spark still refuse lists, until #271; structs and lambdas stay
Polars-only for now.

### Struct fields, list elements and lambdas

Ibis's struct fields (`t.s.a`), list elements (`t.l[0]`, a constant index,
negative from the end), `length()` of a list, and `map`, `filter` and
`contains` on lists are verified (#94). A lambda may read only its element
and constants, so `contains(v)` needs a constant `v`. A NULL element matches
only NULL in `contains`. `verify` reports an error in a lambda's body on any
element as the row's. Polars runs them; for DuckDB, see "Lists run on
DuckDB". This also fixes the Ibis producer reading `t.select(a=t.s.a)`
as the table's first column.

### A batch updates a source table at the cost of the change

Applying a batch to a pipeline's copy of a source table no longer groups the
whole table. A batch of inserts appends them, and deletes touch only the rows
equal to a deleted row. On the metrics benchmark (2.4 million rows, one minute
of samples per refresh) this was about 200 ms of a 365 ms refresh.

### A stale checker fails with a clear message

`substrait-check --version` prints the checker's protocol, and sverify checks
it once per process: a checker older or newer than the package raises
`sverify.errors.CheckerVersionError`, which says how to rebuild it (`uv sync`
or `lake build substrait-check`), where a stale build used to fail later with a
`KeyError`.

### `inf - inf` and `0 * inf` are NaN under `semantics="duckdb"`

With DuckDB's semantics, `+`, `-` and `*` of doubles now lift to what DuckDB
computes: NaN for `inf - inf`, `-inf + inf` and `0 * inf`, as `/` already
gave for `inf / inf` and `0 / 0`. Lean's generated lift table states them
exactly (`DuckFn.addDouble`, `subDouble`, `mulDouble`), so the plan Lean writes
back runs on DuckDB and gives NaN too, where it used to raise "domain error".
The reference semantics still raises there (#257).

### Engine facts: JSON only, and an `io` layer

The facts in `characterization/<engine>/facts/` are the record: the generated
`FACTS.md` overviews, `python -m sverify_dev.facts --write` and their step in
the `Generated files` workflow are gone; `python -m sverify_dev.facts` checks the
documents. `fact.schema.json` has a layer and an area `io` (how an engine reaches
data: extensions, catalogs, object stores, credentials) and a status
`workaround`. The first: DuckDB's `unity_catalog` extension's ATTACH ignores a
named secret unless it names it (`duckdb-IO1`) and ignores the vended `endpoint_url`, so a
MinIO behind Unity Catalog needs DuckDB's `s3_endpoint` settings (`duckdb-IO2`);
its `delta` reader is then denied with the table-scoped keys (`duckdb-IO3`, open).

### A fast default test suite

`poe test` runs the fast Python tests on 2 workers: it leaves out the tests
marked `slow` (engine agreement on many queries, long streams, replays, and the
Spark tests) and runs a tenth of each Hypothesis test's examples (the `dev`
profile, `SVERIFY_PROFILE`). `poe test-all` and `poe qa` run every test with
the full counts, as CI does; CI splits the `core` tests into three shards
(`SVERIFY_SHARD`, `python/tests/conftest.py`).

### Nightly wheels

Each night, when `main` has changed, the Wheels workflow builds and tests the
wheels for every platform and publishes them as the rolling
[`nightly` pre-release](https://github.com/AlexanderNenninger/substrait-lean/releases/tag/nightly),
versioned `<next minor>.dev<commits>+g<sha>`. Install them with
`uv add "sverify>=0.4.0.dev0" --find-links https://github.com/AlexanderNenninger/substrait-lean/releases/expanded_assets/nightly`
or `pip install --pre sverify --find-links …`; `python/README.md` has the
details. Each build's wheels stay on the release for 30 days, so a pinned wheel
URL works that long. They never go to PyPI.

### No more Intel macOS wheels

Wheels exist for Linux (x86_64, aarch64) and macOS on Apple silicon (arm64).
On an Intel Mac, pip and uv build `sverify` from the sdist, which needs
[elan](https://github.com/leanprover/elan).

### The tour is five notebooks

The tour has three workflows (duplicate payments, sensor alerts, an orders
mart) and two guides: contracts (chapters 4 to 8 merged) and pipelines and
engines (chapters 9 to 12 merged). The start page and the chapters on how it
works moved to `docs/how-it-works.md`. Chapter 17 is now
`catalogue/backend_semantics.py`.

### Windows over time frames recompute only the rows near the change (tested)

A node of window aggregates over bounded RANGE frames of one time column
(`range=(-ibis.interval(minutes=5), 0)`) recomputes only the output rows
whose frames a batch's rows fall in, from the input rows those frames read.
This strategy is tested, not proved: `status()` and the refresh summary say
"touched frames recomputed (tested, not proved)", and the lemma it rests on
is #458 (#294).

### Touched groups read only the touched time range

When one of an aggregate's group keys is a fixed-width time bucket
(`ts.truncate("m")`, `ts.bucket(...)`), recomputing the touched groups reads
the input through the range those buckets cover, so the engine skips the
other rows while it scans. The semi-join on the keys still picks the exact
rows, and a touched NULL bucket reads the whole input.

### Aggregates recompute only the groups a batch touches

A node that ends in a `GROUP BY` over an input with delta rules no longer
recomputes and diffs its whole result on every refresh. It takes the group
keys of the input rows the batch inserts or deletes, recomputes those groups
(a semi-join on the keys) and replaces their rows, for any measure: MIN, MAX,
AVG, COUNT, SUM and the rest. Lean proves the split
(`TouchedGroups.touched_sound`). `status()` and the refresh summary say which
strategy ran. Other nodes without delta rules are still recomputed and
diffed, and #248 stays the issue for delta rules of aggregates.

### Windows recompute only the partitions a batch touches

A node whose window functions share one `PARTITION BY` (with the partition
keys among its columns) recomputes only the partitions a batch touches, the
way an aggregate recomputes its touched groups. Lean proves it from
`windowEval_sharded` (`TouchedGroups.touched_window_sound`), for inputs
without ties on the partition and sort columns. Windows with different
partitions, or none, are still recomputed and diffed.

### `division_type: TRUNCATE` is accepted

A plan whose `modulus` states `division_type: TRUNCATE` was refused,
although the remainder already takes the dividend's sign. It is now
accepted; `FLOOR` is still refused, as the model does not compute it.

### `approx_nunique` is refused

Ibis's `approx_nunique()` was translated as the exact `nunique()`. Each
engine computes its own estimate, so no plan gives the same answer
everywhere; it is now refused, with a hint to use `nunique()` for the exact
count.

### Isthmus support removed

sverify no longer compiles SQL strings with Isthmus (substrait-java's
Calcite-based compiler). Its frontends are Ibis and SQL through sverify's
own producers (#211, #231). `sverify.engines.isthmus_json`,
`sverify.engines.SQL_PRODUCERS`, `sv.connect(sql_producer=...)` and the
`SVERIFY_ISTHMUS` variable are gone. SQL strings need the `datafusion` extra
until the SQLGlot frontend replaces DataFusion's producer.

### Maintainer tooling leaves the wheel

The coverage harness, the query catalogue, the fuzzers, DuckDB's
sqllogictest replay and the example pipelines (`sverify.coverage`,
`sverify.catalogue`, `sverify.fuzz`, `sverify.duckdb_fuzz`, `sverify.slt`,
`sverify.examples`) were internal, and only the tests and CI used them. They
now live in `python/tools/sverify_dev` in the repository and are no longer
installed with sverify: about 4,000 lines fewer in the wheel.

### Fixed: a sink kept another plan's rows after the plan changed

If you use 0.3.0 and change a node's transform while keeping its sink,
upgrade. The sink recorded which plan wrote each state, but only compared
the state's epoch (the sum of the source versions) when deciding what to
write. So a job restarted with a new plan, at source versions the sink had
already committed, skipped the write: the table kept the old plan's rows and
its contract, while the node held the new plan's state. On the next source
change it merged the new plan's change on top of the old plan's rows, and
the table was wrong from then on, without an error. This affected
`DeltaSink`, `IcebergSink`, `sink_from` and sinks of your own that override
`committed()`.

A sink whose last commit came from another plan (`Contract.plan` differs) is
now overwritten with the new plan's whole state, and the refresh reports the
write as `overwrite`. `DeltaSink` replaces the table's schema and drops the
CHECK constraints it added for the old plan that the new one does not prove,
then adds the new plan's in the commit that records the epoch, so a job
stopped in between writes the state again. `IcebergSink` replaces the
table's schema in the overwrite's transaction. Constraints that another
writer added still stop the write.

A table is affected if you restarted a job with a changed plan before its
sources moved on. If it has not written a change since, the first refresh
after upgrading overwrites the table. If it has, that MERGE recorded the new
plan, and the fix cannot tell the table is wrong: delete the table, or point
the sink at a new location, and refresh to write it in full.

### Fixed: a node without a contract is planned again after a schema change

A node of a plain function, such as `orders.pipe(lambda t: t.select(t.id))`,
counted as contracted, so a dropped column, or a column widened beyond what
its values used to fit, raised `SchemaError` instead of planning the node
again. It is now planned again and recomputed, and its sink is overwritten.

### Changed: no operation creates a NaN

A NaN in your data still passes through, but an operation on numbers no
longer makes one where IEEE would. `inf - inf`, `0 * inf`, `inf / inf`,
`fmod(inf, y)`, a negative number to a fractional power, `sin`, `cos` or
`tan` of an infinity, and a grouped double `SUM` or `AVG` of both `+inf` and
`-inf` now raise a domain error on DuckDB, Polars, Spark and Snowflake, and
`verify` reports "domain error" unless the plan rules it out. So a job with
no NaN in its inputs has none in its outputs. For double arithmetic on
columns `verify` cannot bound, add bounds such as `_.x < 1e300` and
`_.x > -1e300` to `requires`. Adding a constant, or a whole-number power,
needs none. A plan that asks for `on_domain_error: NAN` is refused, and
`on_division_by_zero: IEEE` still gives NaN for `0.0 / 0.0`, as it asks.
DataFusion still gives NaN where the others raise (#257).

### Fixed: `%` of doubles gave wrong values

A plan that takes the remainder of doubles, such as `x % 2.5`, passed the
check but was evaluated on the doubles' internal codes, so its values were
wrong (`7.5 % 2.0` came out as a 300-digit integer). It is now C's `fmod`,
as DuckDB, DataFusion and Spark compute `%`: the result has the sign of the
dividend (`-7.5 % 2.0` is `-1.5`), a NaN gives NaN, an infinite dividend
raises (see above), and an infinite divisor gives the dividend. The value is exact. A zero
divisor is an error, as for integers, so `verify` reports "division by zero"
unless the plan rules it out (`WHERE y <> 0.0`). The Polars translation gives
the same results, although Polars' own `%` takes the divisor's sign.
Substrait itself defines no `modulus` of doubles (#203).

Substrait defines no `modulus` of doubles, so plans now call sverify's own
`sverify_fmod` for it, which the Ibis producer and the SQL lift emit for `%`
of doubles and which DataFusion runs as its own `%`. sverify still reads the
`modulus` of doubles that DataFusion's producer writes (#256).

## 0.3.0 (2026-11-01)

### Licensed under the MPL-2.0

sverify now has a license, the Mozilla Public License 2.0; 0.2.0 and earlier
were published without one. You can use sverify in open and proprietary
products alike. If you distribute changes to sverify's own files, they stay
under the MPL. The vendored `ibis_substrait` stays under Apache-2.0.

### Nodes compose left to right with `.pipe`

A job now reads in the order its data flows
([#189](https://github.com/AlexanderNenninger/substrait-lean/issues/189)).
It adds to the API and changes nothing that exists.

```python
paid_orders = orders.pipe(paid).write(DeltaSink("lake/paid"))     # chain, then store
enriched = paid_orders.pipe(enrich, customers=customers)          # fan-in by keyword
regional = paid_orders.pipe(
    sv.sql("SELECT o.*, c.region FROM orders o JOIN customers c ON c.cid = o.cid"),
    customers=customers,
)                                                                 # SQL is a step
quick = orders.pipe(lambda t: t.filter(_.amount > 0))             # no contract
sv.group(paid_orders.pipe(daily_totals), enriched).refresh()      # fan-out
```

- `Node.pipe(step, /, **inputs)`, and `pipe` on every source in
  `sverify.io`, apply a step to the node: the chained node fills the step's
  first table parameter, and the other inputs come by keyword. It builds the
  same node and plan as the call form `paid(orders)`, which stays public.
  A missing, duplicate or unknown input raises `TypeError` naming the step's
  parameters.
- A step is a contracted transform, a plain function from Ibis tables to an
  Ibis table (a transform with no contract), or `sv.sql(query)`.
- `sv.sql(query, *, as_=None)` without tables is a step whose inputs are the
  tables the query reads (not its CTEs, and each once). The keyword inputs
  bind their own names, and the chained node binds to the one table left
  over. A table with no input, an unused chained node, a keyword the query
  doesn't read, or an `as_` that isn't the table left over raises
  `TypeError`. `sv.sql(query, orders=orders)` inside a transform is
  unchanged.
- The README, the tour and the API reference lead with `.pipe`.

### Your own sources and sinks

Writing a source or a sink no longer means knowing sverify's internals
([#156](https://github.com/AlexanderNenninger/substrait-lean/issues/156)).

- `sverify.io.Source`: implement `read(since)`, which returns new rows and a
  cursor as a `Batch` (`kind="append"`, `"snapshot"` or `"changes"`).
  sverify numbers the reads as versions, keeps the table, and hands nodes
  the exact change. The refresh report says what the batches assume, and
  `refresh(audit=True)` reads the table again in full to check it, also
  when no batch arrived. `from_query(fn, cursor_on=...)`, `from_frame(fn)`
  and `from_files(path)` build one.
- `sverify.io.Sink`: implement `write(change)`, which gets a `SinkChange`
  (rows added and removed, or the whole table, and the contract), and
  optionally `committed()`. Exactly-once skipping and contract recording
  happen once, in the base class. `sink_from(fn)` hands the whole table to
  a function. Nodes reading a stored node of your own sink read what was
  written, with its exact changes. `DeltaSink` and `IcebergSink` are now
  subclasses, and every sink reports a `SinkWrite` (new mode `"update"`;
  `version` may be None).
- The full protocol for table formats is public as
  `sverify.io.VersionedSource`, with `Snapshot` and `SourceBatch`, whose
  `unchanged`, `from_changes` and `from_snapshot` build what `changes`
  returns. `Pipeline` no longer special-cases `StaticSource`: any source
  with a `digest` gets it recorded.
- `sverify.io.Storage` holds object store options shared by several tables:
  a mapping, or a function returning fresh options whenever a table is
  opened, so expiring tokens renew; `repr` shows option names only.
  `DeltaSource` and `DeltaSink` take one, or a function, as
  `storage_options`.
- A sink's `app_id` now defaults to `sverify:<sink name>` (it was the
  node's name, which is the same unless it clashed with a source's).
- `Contract.from_json` ignores fields it does not know, so contracts can
  gain fields without breaking the readers of this version.

### A pytest plugin for transforms and contracts

`sverify.testing` is now public
([#180](https://github.com/AlexanderNenninger/substrait-lean/issues/180)), and
installing sverify registers a pytest plugin (the `pytest11` entry point
`sverify`, off with `-p no:sverify`).

- `assert_contract(node)` asserts that every contract in a node's lineage is
  proved. With `data=` it runs the node on those rows: test data that breaks
  a precondition is reported with its rows, the output is checked against
  the postconditions, and with `expected=` it is diffed against the expected
  rows (missing and unexpected rows, as bags).
- `assert_engines_agree(node, data)` runs the node on every installed engine
  and diffs their results.
- `cases(node, max_rows=5)` is a Hypothesis strategy of input tables that
  meet a node's preconditions, for property tests of the code around it.
  It needs the new `testing` extra (`pip install 'sverify[testing]'`).
- The fixtures `sv_source(rows, schema, name=...)` (an in-memory source,
  also `sverify.testing.source`) and `sv_engine`, which runs a test once per
  installed engine (`installed_engines()`), or per engine of
  `--sv-engines=duckdb,polars`.

`python/tests/test_plugin_example.py` is an example test file, and
`python/tests/test_tour.py` tests the tour's transforms with the plugin.

### Ibis string functions

More of Ibis's string API is checked and runs on every engine
([#49](https://github.com/AlexanderNenninger/substrait-lean/issues/49)):
`lpad`/`rpad`, `repeat`, `reverse`, `replace`, `ilike`, `ascii`,
`levenshtein`, `right`, `find` with a start, `join` (`concat_ws`),
`find_in_set`, `capitalize` and slices. Each has the meaning of Ibis's
DataFusion SQL, by code point. A `repeat` past 2³¹ − 1 bytes is an
`overflow` error, which the checker rules out for a constant string with a
bounded count.

- Polars computes all of them exactly. DuckDB, Snowflake and Spark raise
  "non-ASCII text differs between engines" for `reverse`, `ascii`,
  `levenshtein` and `ilike` on non-ASCII text, and refuse `replace` with an
  empty pattern.
- `translate` is refused: DataFusion translates grapheme clusters.

### Fixes

- Written plans keep a projected literal's declared type: doubles,
  timestamps and typed NULLs no longer come out integer-typed
  ([#96](https://github.com/AlexanderNenninger/substrait-lean/issues/96)).
- The tour notebooks declare the extras they use (`sverify[datafusion]`,
  `sverify[datafusion,polars]`), so they run in their own sandbox, as molab
  runs them
  ([#197](https://github.com/AlexanderNenninger/substrait-lean/issues/197)).

## 0.2.0 (2026-11-01)

A new public API, built around transforms that compose
([#164](https://github.com/AlexanderNenninger/substrait-lean/issues/164)).
It is a clean break: the old names are gone, with no deprecated aliases. The
proofs, the Lean model and what each engine computes are unchanged.

### Transforms compose; there is no pipeline object

```python
import sverify as sv
from sverify.io import DeltaSink, DeltaSource

orders = DeltaSource("s3://lake/orders")
p = paid(orders).write(DeltaSink("s3://lake/paid"))      # stored, and a source downstream
r = revenue(p).write(DeltaSink("s3://lake/revenue"))

r.refresh()                    # DuckDB in memory by default
r.refresh(engine="polars")     # or "datafusion", "spark", a Spark session
r.to_arrow(); r.to_polars(); r.to_pandas(); r.table
```

- A contracted transform (`@sv.transform`) called on a source or a node
  builds a `Node`. The contract is checked when the node is built: a link
  whose upstream guarantees don't imply the downstream assumptions raises
  `CompositionError` at once. Called on Ibis tables, a transform still
  returns an Ibis expression.
- Without a `.write` between transforms, they fuse into one plan and one
  incremental view, and the intermediate rows are never stored.
- `.write(sink)` stores a node, in the middle of a job or at its end, exactly
  once per state. It returns a node that downstream transforms read as a
  versioned source (Delta's Change Data Feed, Iceberg's snapshots), building
  on the contract its own stage proved.
- `refresh()` on any node brings its whole lineage up to date, upstream
  first, refreshing every node once per call and writing every stored node
  once. A restarted job rebuilds the same nodes; the first refresh resumes
  each stored node from its table.
- The engine is chosen at refresh time, not when the job is built.
  `"spark"` and Spark sessions are new as engines for maintained results.
- `sv.group(a, b).refresh()` refreshes several outputs against the same
  source versions and shares the stored nodes they read; `.status()` reports
  on each.
- `node.plan` is the plan Lean checked, for `sverify.engines`.

### SQL models

A transform's body can be SQL over its inputs, by keyword name:

```python
@sv.transform(requires={"orders": ["amount_cents >= 0"]}, ensures=["revenue_cents >= 0"])
def revenue(orders):
    return sv.sql("""
        SELECT region, coalesce(sum(amount_cents), 0) AS revenue_cents
        FROM orders GROUP BY region
    """, orders=orders)
```

`sv.sql(query, **tables)` returns an Ibis table, so a SQL model is an
ordinary node. It fuses with its neighbours, can be stored with `.write`,
composes with Ibis transforms on either side and reads several inputs. Its
schema and plan come from DataFusion's SQL producer, or Isthmus's without
DataFusion, and work on the placeholder tables nodes are built from. A query
the producer can't plan, or a plan Lean refuses, raises `Unsupported` saying
which part; without either producer the error names the `datafusion` extra.

### A small namespace

`import sverify as sv` holds eleven names: `transform`, `sql`, `verify`,
`unique`, `references`, `Report`, `Changes`, `group`, `connect`, `asof_join`
and `Node`. Three submodules hold the rest:

- `sverify.io`: `DeltaSource`, `DeltaSink`, `IcebergSource`, `IcebergSink`,
  `SinkWrite`, `Contract`, `StaticSource`.
- `sverify.engines`: running plans, SQL dialects and plan tools.
- `sverify.errors`: the exceptions.

Every other module (`sverify.incremental`, `sverify.contracts`,
`sverify.engine`, `sverify.sql`, `sverify.partition`, the per-engine modules,
`sverify.ibis_substrait`, `sverify.catalogue`, `sverify.coverage`,
`sverify.fuzz`, `sverify.testing`, `sverify.counterexample`,
`sverify.display`, `sverify.examples`, `sverify.io.delta`,
`sverify.io.iceberg`) is internal and may change in any release.

### Other changes

- Sinks no longer take a view: `DeltaSink(uri)`, `IcebergSink(catalog,
  identifier)`, attached by `node.write(sink)`. There is no public
  `sink.write()`: refresh writes. Delta and Iceberg sinks report through one
  type, `SinkWrite` (it replaces `IcebergWrite`).
- Sources and sinks take `name=`, the table's name in the plans that read
  them. It defaults to the last part of the URI or identifier.
- `StaticSource.apply(sv.Changes(...))` changes some rows of an in-memory
  source; the next refresh gets exactly that change, where `replace` makes
  it diff the whole table. `StaticSource` takes `name=`.
- A node without delta rules (left join, aggregate, window, `DISTINCT`,
  `LIMIT`) is recomputed and diffed, as views were inside a `Pipeline`. The
  standalone `IncrementalView`'s refusal (`NotIncremental`) is no longer on
  the public path.
- Incremental views over SQL strings become transforms whose body is
  `sv.sql(...)`.
### Fixes

- Arithmetic on double literals (`3.0 / 2.0`, a `CASE` of double literals
  plus `1.0`) used the integer operators on the literals' codes, which gave
  false proofs; the parser now reads a double literal, a cast to a double or
  such a `CASE` as a double
  ([#97](https://github.com/AlexanderNenninger/substrait-lean/issues/97),
  [#155](https://github.com/AlexanderNenninger/substrait-lean/pull/155)).
- Booleans are ordered FALSE < TRUE, as DataFusion orders them; `b < TRUE`
  was NULL in the model
  ([#154](https://github.com/AlexanderNenninger/substrait-lean/issues/154),
  [#155](https://github.com/AlexanderNenninger/substrait-lean/pull/155)).
- A bare double literal (`SELECT 1.5 AS c`) is written as an `fp64` literal,
  not as an integer holding its code, and `substrait-check` prints such a
  column as doubles. `0.0` and `CAST(NULL AS DOUBLE)` still come out with an
  integer column type (part of
  [#96](https://github.com/AlexanderNenninger/substrait-lean/issues/96),
  [#166](https://github.com/AlexanderNenninger/substrait-lean/pull/166)).
- A `DeltaSink` refused its second write when a guarantee had parentheses
  that Delta drops when it stores a CHECK constraint
  (`(x IS NULL) OR (x > 0)`).

### Moved

| 0.1 | 0.2 |
|---|---|
| `sv.Pipeline`, `pipe.source`, `pipe.view`, `pipe.refresh` | transforms on sources, `node.write(sink)`, `node.refresh()`, `sv.group(...)` (`Pipeline` is internal: `sverify.incremental`) |
| `sv.IncrementalView(con, query, name)`, `view.apply`, `view.rows()` | a transform on a `StaticSource`, `source.apply(sv.Changes(...))`, `node.refresh()`, `node.to_arrow()` (`IncrementalView` is internal) |
| `pipe.view(..., resume=source.stored())` | build the nodes again; the first refresh resumes |
| `DeltaSink(uri, view).write()` | `node.write(DeltaSink(uri))`, written by `refresh` |
| `IcebergSink(catalog, identifier, view).write()` | `node.write(IcebergSink(catalog, identifier))` |
| `sverify.io.SinkWrite`, `sverify.io.IcebergWrite` | `sverify.io.SinkWrite` |
| `sv.StaticSource` | `sverify.io.StaticSource` |
| `sv.Changes` | `sv.Changes` (unchanged) |
| `sv.connect`, `sv.transform`, `sv.verify`, `sv.unique`, `sv.references`, `sv.Report`, `sv.asof_join` | unchanged |
| `sv.run_plan` | `sverify.engines.run` |
| `sv.run_substrait_json` | `sverify.engines.run_substrait_json` |
| `sv.create_table` | `sverify.engines.create_table` |
| `sv.table_rows` | `sverify.engines.table_rows` |
| `sv.ENGINES` | `sverify.engines.ENGINES` |
| `sv.SQL_PRODUCERS` | `sverify.engines.SQL_PRODUCERS` |
| `sv.Connection` | `sverify.engines.Connection` |
| `sv.substrait_json` | `sverify.engines.substrait_json` |
| `sv.isthmus_json` | `sverify.engines.isthmus_json` |
| `sv.written_plan` | `sverify.engines.written_plan` |
| `sv.delta_plans` | `sverify.engines.delta_plans` |
| `sverify.sql.to_sql`, `Dialect`, `Unsupported` | `sverify.engines.to_sql`, `Dialect`, `Unsupported` |
| `sverify.sql.duckdb.DUCKDB`, `sverify.sql.snowflake.SNOWFLAKE`, `sverify.sql.spark.SPARK` | `sverify.engines.DUCKDB`, `SNOWFLAKE`, `SPARK` |
| `sverify.partition.run_sharded` | `sverify.engines.run_sharded` |
| `sverify.spark_engine.run` | `sverify.engines.run_spark` |
| `sverify.spark_engine.SPARK_CONF` | `sverify.engines.SPARK_CONF` |
| `sv.VerificationError` | `sverify.errors.VerificationError` |
| `sv.PreconditionError` | `sverify.errors.PreconditionError` |
| `sv.PostconditionError` | `sverify.errors.PostconditionError` |
| `sv.CompositionError` | `sverify.errors.CompositionError` |
| `sv.NotIncremental` | `sverify.errors.NotIncremental` |
| `sv.SqlError` | `sverify.errors.SqlError` |
| `sverify.incremental.SchemaError` | `sverify.errors.SchemaError` |
| `sverify.incremental.AuditError` | `sverify.errors.AuditError` |
| `sv.Issue`, `sv.References`, `sv.Unique` | internal (`sverify.contracts`); `sv.unique` and `sv.references` build them |
| `sverify.io.ColumnStats`, `sverify.io.stats_facts`, `sverify.io.Stored` | internal (`sverify.io._common`, `sverify.incremental`) |
