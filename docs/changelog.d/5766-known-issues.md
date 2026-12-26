### Known issues that ordinary use can meet

#### On Spark, a relative `SVERIFY_STATE_LOCATION` can lose rows

If `SVERIFY_STATE_LOCATION` is a relative path and a job changes its working directory after Spark has started, a
node that keeps state, such as a join, loses rows, in a proved node and without a message
([#5803](https://github.com/AlexanderNenninger/sverify/issues/5803),
[#5832](https://github.com/AlexanderNenninger/sverify/issues/5832)). If the directory changes before the first
refresh, the sink is created empty. If it changes later, each new row is lost.

Set an absolute path that the driver can read too, or a URI such as `s3://bucket/state`. The same should happen on a
cluster whose driver can't see the state's directory, which we haven't run. We haven't tested how to repair a sink
that has lost rows.

Polars gives the right rows after such a change of directory. It loses a row only if an error makes the listing of
a state directory come back empty.

#### Two jobs on one Delta sink can store a row twice

If one job vacuums a Delta sink while another job refreshes it, the next job that starts on the sink can store the
last rows a second time ([#5766](https://github.com/AlexanderNenninger/sverify/issues/5766)). It happens where the
other job commits between the compaction and the vacuum, in `maintain(vacuum_retention=…)` or in a refresh of a
sink with `compact_every` and `vacuum_retention`.

- Run `maintain(vacuum_retention=…)` when no job refreshes the sink. If two jobs write one sink, leave
  `vacuum_retention` out of both.
- `refresh(audit=True)` after a restart raises AuditError if the sink has such rows. To repair it, write the
  node to a new sink, and keep the old table until you have compared the two: the new one has only the rows that the
  sources still hold.

#### A source table that is recreated with the same file name can keep its old rows

If a Delta source table is dropped and created again while a job keeps running, and a data file of the new table
has the name of an old one, the job can miss that file's rows
([#5730](https://github.com/AlexanderNenninger/sverify/issues/5730)):

- A node with a filter, in the transform or as the source's `where`, misses them if the filter kept no row of the
  old file.
- A node without a filter keeps the old file's rows if the new table is at the version the old one had.

Writers that put a random id in their file names, such as delta-rs, aren't affected. Start the job again after
you recreate the table, before its next refresh. If the sink is already wrong, starting the job again isn't enough:
write the node to a new sink from the new job, and keep the old table until you have compared the two.

#### A source's `where` on a zoned timestamp depends on the host's time zone

On a host whose time zone isn't UTC, a Delta or Iceberg source can read the wrong rows if its `where` compares a
timestamp with a time zone to a date or time without an offset, as in `where="ts >= '2026-01-01'"`, or uses a
function of the column, as in `hour(ts) < 6` ([#5677](https://github.com/AlexanderNenninger/sverify/issues/5677)).
UTC is right. 0.12.2 warns once for each source and `where` that this concerns, and names the bound to write.

- On DuckDB, the first load uses UTC and is right. Later refreshes, for a Delta source those through its change
  feed, use the host's zone. The table then misses new rows near the bound and keeps deleted ones, or the
  refresh stops with `cannot delete`.
- On Polars, the first load uses the host's zone too, so a table that Polars wrote has the wrong rows
  near the bound from the start.

Write the bound with its offset, `ts >= TIMESTAMPTZ '2026-01-01 00:00:00+00'`, which is right and doesn't warn.
Changing the filter doesn't repair rows that are already stored: write the node to a new sink, and keep the old
table if the source no longer has every row. A column without a time zone isn't affected. 0.9.0 to 0.12.1 do the
same, without the warning. 0.13 will read the bound in UTC and check the sinks that were written before.

#### A source of your own can lose its first batch

If the first `read()` of your own source returns a record batch reader or an Arrow stream, and the source doesn't
declare `schema=`, its first batch is lost, in a proved node and without a message
([#5728](https://github.com/AlexanderNenninger/sverify/issues/5728)). Declare `schema=`, or return an Arrow
table.

A table that has lost the batch stays wrong until you repair it. Declare `schema=` first:

- If the source has no `restore`, start the job again on the same sink, which computes the table again. If the source
  no longer returns its old rows, write the node to a new sink instead, and keep the old table.
- If the source has `restore`, a job on the same sink resumes and stays wrong. Write the node to a new sink. In our
  run its first refresh brought the lost batch back. Rows that the source got after its first batch should come
  with the next refresh, which we haven't run.

#### On DuckDB and Spark, a product of decimals can be rounded in a choice or a union

Two forms of a query that put a value with fewer decimal places first round what is computed from them to the places
of that value, under a proved verdict and at a first run too
([#5715](https://github.com/AlexanderNenninger/sverify/issues/5715)):

- A choice with a remainder of a product after a column, a constant or a whole number:
  `ibis.ifelse(late, price, (price * rate) % 5)`, or the same `CASE` in SQL.
- An Ibis union of a column with a product or such a remainder:
  `t.select(v=t.price).union(t.select(v=t.price * t.rate))`. The union's own rows are right, and so is the same
  query written in SQL.

On DuckDB, sums, averages, arithmetic, comparisons and filters over both forms are wrong. On Spark, sums and
arithmetic are; filters, comparisons and averages are right. Polars refuses both forms.

Cast the remainder in a choice, and every input of a union, to one type with enough decimal places for every value:
for a product or its remainder, as many as both factors have together. With `price` as `decimal(9,2)` and `rate` as
`decimal(4,2)` that's four:

```python
wide = "decimal(13, 4)"
t.select(v=t.price.cast(wide)).union(t.select(v=(t.price * t.rate).cast(wide)))
```

A cast to the type that Ibis gives the product, here `decimal(9, 2)`, changes nothing
([#5686](https://github.com/AlexanderNenninger/sverify/issues/5686)).

#### A column added to a source can cost a node its old rows

If somebody adds a column to a Delta or Iceberg source table, a node that reads the table is computed again when its
job starts anew, also if the node doesn't use the column
([#5793](https://github.com/AlexanderNenninger/sverify/issues/5793)). If the node also reads a source that no longer
returns its old rows, such as `from_query`, the rows that came from them are gone from the sink. No error says so, only
`the plan changed` in the refresh's report. With an Iceberg source this happens at the first start after the change,
with a Delta source at a later one.

The first refresh with 0.12.2 of a table that 0.12.1 wrote stops with `SinkKept` instead, if the change shows then.
Later ones lose the rows as before.

Before you start such a job again, check whether the query source still returns every row that the sink was computed
from. If it doesn't, write the node to a new sink, and keep the old table: only it has the old rows.

#### The quarantine table can replace a table of somebody else

With `on_violation="quarantine"` or `"hold"`, the first refresh of a node over a `DeltaSink` replaces any table that
already has the name of the sink with `_quarantine` after it, without a message, even if it sets no row aside
([#5779](https://github.com/AlexanderNenninger/sverify/issues/5779)). Before you turn either on, check that no table
has that name. The replaced rows stay in the Delta table's history until a vacuum.

### Other known issues

#### A false condition on a computed decimal column can be proved

sverify can prove a false condition on a column that an earlier step computed from a decimal
([#5685](https://github.com/AlexanderNenninger/sverify/issues/5685)). The next step's proof takes the
column with too few digits, before or after the decimal point. With `price` as `decimal(9,2)` and
`rate` as `decimal(4,2)`, let one transform compute `fee=t.price * t.rate`, and the next keep
`_.fee < 0.01` with `ensures=[_.fee <= 0]`. That is proved, and a fee of 0.0005 breaks it. A third
transform that requires the condition accepts it, and the row is stored without a message. The value that is
stored is right in the cases we tried, on DuckDB and Polars; the condition is what's false.

The same happens, whether or not the first step is stored, where the first step computes

- a product or a sum of two decimals (we haven't tried a difference; treat it the same);
- a decimal combined with a constant, an integer or a double, such as `price * 0.05` or `price + 1`;
- a sum or an average of decimals, or a maximum of products;
- `greatest`, `least` or a choice of a decimal and an integer;
- an Ibis union of a decimal column with a sum of decimals.

Put the steps into one transform, where the false condition isn't proved. Or cast the column in the
first step to a type that holds it: a sum with a double to `float64`, as in
`(t.x + t.price).cast("float64")`, and a product, as in
`(t.price * t.rate).cast("decimal(18, 4)")`, to a decimal with as many
decimal places as both factors have together: `decimal(18, 4)` for two columns with 2 places each,
`decimal(38, 6)` for 4 and 2. With fewer, Ibis can drop the cast
([#5686](https://github.com/AlexanderNenninger/sverify/issues/5686)). If one factor has no decimal places, as in `decimal(18,4)` times `decimal(9,0)`, cast to
`decimal(38, 4)`: Ibis drops the cast to `decimal(18, 4)` there too.
The example is proved by 0.9.0 to 0.12.1, too.

#### Ibis arithmetic with a constant like 0.1 is computed in double

DuckDB reads the `0.1` in Ibis's SQL as a decimal, so Ibis on DuckDB computes `t.n * 0.1`,
`t.n % 0.1` and `ibis.literal(0.1) + ibis.literal(0.2)` exactly. Sverify computes them in
double and can report a plan as proved that gives other rows
([#5616](https://github.com/AlexanderNenninger/sverify/issues/5616)). Over an integer column
`n`, `t.filter(t.n * 0.1 == 0.3)` drops the row with 3, and `t.n % 0.1` gives 0.0999…
instead of 0. Until this is fixed, write the constants as decimals:
`t.n * Decimal("0.1") == Decimal("0.3")`. SQL queries aren't affected.

The same holds for a `float32` constant: `t.d == ibis.literal(0.1, "float32")` of a double
column compares with 0.10000000149011612, where Ibis on DuckDB compares with 0.1. Write
`t.d == 0.1`. 0.12.0 and 0.12.1 behave the same with `t.n * 0.1`; the `float32` constant was
run on 0.12.1 only.

#### Rounding a `float32` list element gives other values than Ibis on DuckDB

Ibis on DuckDB rounds an element of an `array<float32>` in single precision: `t.l[0].round(2)` of 0.1 gives
0.10000000149011612. Sverify rounds it in double and gives 0.1, under a proved verdict, so a comparison such as
`t.l[0].round(2) == 0.1` keeps other rows
([#5576](https://github.com/AlexanderNenninger/sverify/issues/5576)). The same holds for an element of a nested list,
of a `collect()` and of `ibis.array([t.f, t.g])`, and for `ibis.greatest(t.f, t.g).round(2)` over `float32` columns.
Rounding a `float32` column itself is refused.

Cast before you round: `t.l[0].cast("float64").round(2)`, or the whole list to `array<float64>`. Ibis and sverify
then give the same values.

#### Ibis drops a cast that rounds a decimal product to Ibis's own type

Ibis gives a product of two decimals the larger number of decimal places of its factors, though the
product has as many as both together. A cast of the product to exactly the type Ibis gives it is
dropped without a message, so sverify never sees it
([#5686](https://github.com/AlexanderNenninger/sverify/issues/5686)). With `price` as `decimal(9,2)` and
`rate` as `decimal(4,2)`, `(t.price * t.rate).cast("decimal(9, 2)").sum()` adds up products with four
places, where the query rounds each to two. To round, cast to another precision,
`(t.price * t.rate).cast("decimal(18, 2)")`; `(t.price * t.rate).type()` shows the type to avoid. In SQL the
cast is kept. 0.12.1 does the same.

#### On Polars, a node over a computed decimal can stop

On Polars, a node stops at its first refresh with `the plan expects Decimal(…)`, and writes nothing,
if it reads what an earlier node of the same job stored and takes, grouped or total,

- a sum or an average of a stored product of two decimals, as in
  `orders.select("k", fee=orders.price * orders.rate)`, stored, and then
  `fees.group_by("k").agg(total=fees.fee.sum())`;
- a sum of a stored sum of such a product, `(orders.price * orders.rate).sum()`

([#5683](https://github.com/AlexanderNenninger/sverify/issues/5683)). Cast the product in
the first node, `(orders.price * orders.rate).cast("decimal(18, 4)")`, to a decimal with as many
decimal places as both factors have together: `decimal(18, 4)` for two columns with 2 places each,
`decimal(38, 6)` for 4 and 2. With fewer, Ibis can drop the cast
([#5686](https://github.com/AlexanderNenninger/sverify/issues/5686)).
If one factor has no decimal places, as in `decimal(18,4)` times `decimal(9,0)`, cast to
`decimal(38, 4)`: Ibis drops the cast to `decimal(18, 4)` there too.
Or run the second node as a job of its own that reads the stored table. DuckDB is right, and so are a maximum, a `DISTINCT`, a key and a
selection of a stored product on Polars. 0.12.1 does the same.

#### A column of NULLs beside a constant text

A constant text beside a column that holds only `NULL`s can come back as a number on DuckDB and
Spark, in a proved plan ([#5630](https://github.com/AlexanderNenninger/sverify/issues/5630)):

- With Ibis, if one step sets a column to `ibis.null()` and a later one puts the text beside it:
  `n.fill_null("007")` over `t.mutate(n=ibis.null())` gives 7. Give the `NULL` its type,
  `t.mutate(n=ibis.null("string"))`.
- In SQL, if a query with a subquery contains the same `CASE` of nothing but `NULL`s twice, as in
  `coalesce(x, x, '007')` where `x` is
  `CASE WHEN a = 9 THEN NULL::VARCHAR WHEN a = 8 THEN NULL END`. Write `NULL::VARCHAR` in its place.

#### An `ENUM` column is read as text

A table's own `ENUM` column, and a column declared as `ENUM` in `tables=`, is read as text, as in
0.12.1 ([#5377](https://github.com/AlexanderNenninger/sverify/issues/5377)). The SQL that `to_sql`
writes leaves out a cast of an `ENUM` column to `VARCHAR`
([#5657](https://github.com/AlexanderNenninger/sverify/issues/5657)). Rank the text instead, for example
with `ORDER BY CASE s WHEN 'low' THEN 1 WHEN 'mid' THEN 2 WHEN 'high' THEN 3 END`.

#### A `TIMETZ` column is read as `TIME`

A `TIMETZ` column is read as `TIME`, without its offset, so its order, and whether two values
are equal, can be wrong, also in a run
([#5651](https://github.com/AlexanderNenninger/sverify/issues/5651)). 0.12.1 behaves the same.
Until this is fixed, convert the column in the source query:

- To compare for equality, group or join, read it as `CAST(c AS VARCHAR)`.
- To sort, use `extract('epoch' FROM c::TIME) - extract('timezone' FROM c)`, then
  `extract('timezone' FROM c) DESC`.

#### `run_sharded` can miss a split key that is on two shards

`run_sharded` refuses data where rows with equal split keys (`keys=`) are on two shards. Since 0.9.0 it
misses this if the shards hold the key in different physical types
([#5688](https://github.com/AlexanderNenninger/sverify/issues/5688)):

- an unsigned integer on one shard and a signed one on another;
- a fixed-size binary and a plain one;
- a UTC timestamp whose zone is spelled `UTC` on one and `+00:00` on another.

A proved result can then be wrong: a join loses matches, `NOT EXISTS` keeps rows it should drop, and
`DISTINCT` or `GROUP BY` returns a key twice. Data that is split by its key as stated isn't affected.

Cast the split key to one Arrow type in every table of every shard, for example `int64`. The check then
refuses such data.

#### A second node can keep the rows of a source table that was recreated

If you drop a Delta or Iceberg source table and create it again, a second node that is built on the same
source object (`DeltaSource`, `IcebergSource`) and writes to the same sink can keep the old table's rows
([#5711](https://github.com/AlexanderNenninger/sverify/issues/5711)). It happens where the new table is at
the version that the sink was written from. Refreshing the same node again is right, unless a data file of the new
table has the name of an old one ([#5730](https://github.com/AlexanderNenninger/sverify/issues/5730)).

After you recreate a source table, start the job again or create a new source object. If the sink already
has the old rows, starting the job again isn't enough: write the node to a new sink from the new job, and keep the old
table until you have compared the two.

#### A running job misses rows after a Delta CHECK constraint is dropped

If you drop or loosen a CHECK constraint on a Delta table while a job that joins this table keeps running,
the job can miss rows from then on, in a proved node ([#5710](https://github.com/AlexanderNenninger/sverify/issues/5710)). sverify
uses the constraint to filter the other table of the join, and keeps the filter after the constraint is gone.

This can also happen between your own nodes. sverify writes a node's guarantee as a CHECK constraint on its
table. When you loosen the guarantee, the refresh stops, and its error offers dropping that constraint as one
way on. If you drop it, a job that joins the table and keeps running is affected.

- Start every job that joins the table again before new rows arrive. Jobs that start a new process for each
  refresh aren't affected.
- If rows are already missing, starting the job again isn't enough: it keeps the wrong result. Write the node to a
  new sink from the new job, and keep the old table until you have compared the two.

#### Sources that can store wrong or missing rows

In each of these cases a proved node stores wrong rows, or leaves rows out, without a message. All were run
on 0.12.1 and are still open in 0.12.2. The list isn't complete: after rarer events, [#5731](https://github.com/AlexanderNenninger/sverify/issues/5731), [#5735](https://github.com/AlexanderNenninger/sverify/issues/5735), [#5748](https://github.com/AlexanderNenninger/sverify/issues/5748), [#5759](https://github.com/AlexanderNenninger/sverify/issues/5759),
[#5760](https://github.com/AlexanderNenninger/sverify/issues/5760), [#5761](https://github.com/AlexanderNenninger/sverify/issues/5761) and [#5768](https://github.com/AlexanderNenninger/sverify/issues/5768) also gave wrong or missing rows, a wrong table for a callback or a false promise.

- A new file whose column was renamed, in a directory that `from_files` reads: its rows are stored with NULL in
  the old column, and the new column is dropped. Declaring `schema=` doesn't help, and `refresh(audit=True)`
  passes although the rows are wrong. No way round is known
  ([#5746](https://github.com/AlexanderNenninger/sverify/issues/5746)).
- `float64` data in a column that the source first read as `float32`: the values are rounded to `float32`, so 0.1
  is stored as 0.10000000149011612. `refresh(audit=True)` passes although the rows are wrong. For `from_frame`,
  starting the job again stores the right values. For `from_files` no way round is known
  ([#5747](https://github.com/AlexanderNenninger/sverify/issues/5747)).
- A source's `where` that reads the clock, such as `ts <= now()`: a row that is due later never arrives, also
  after a restart. `refresh(audit=True)` after a restart raises AuditError. No way round has been tested
  ([#5740](https://github.com/AlexanderNenninger/sverify/issues/5740)).
- An `IcebergSink` stores an empty list for a `NULL` list of structs, and an empty map for a `NULL` map with struct
  values, and an `IcebergSource` reads them so. A `DeltaSink` stores them right
  ([#5794](https://github.com/AlexanderNenninger/sverify/issues/5794)).
- An Iceberg column that is dropped and added again under its name: the sink keeps the old column's values where
  the table has NULL, also after a restart. `refresh(audit=True)` after a restart raises AuditError. No way round
  is known ([#5732](https://github.com/AlexanderNenninger/sverify/issues/5732)).
- A NaN in the `cursor_on` column of `from_query`, if the query's engine sorts NaN above every number, as DuckDB
  does: the row is stored again at each read, and once a read returns only NaN, later rows are lost. No way round
  is known ([#5754](https://github.com/AlexanderNenninger/sverify/issues/5754)).
- A Delta source table that is dropped and created again at the version it had, while another source of the node
  breaks a condition in the same refresh: once the condition holds again, the node keeps the old table's rows.
  Starting the job again repairs the sink, and so does the next append to the new table
  ([#5798](https://github.com/AlexanderNenninger/sverify/issues/5798)).
- A timestamp column named `__hi`, in the table or by a rename in the query, in a distinct count per hour: an insert
  deletes the hour's row. On DuckDB, a column named `__sverify_pos` in a sink: a delete removes another row. Avoid
  column names that start with two underscores ([#5807](https://github.com/AlexanderNenninger/sverify/issues/5807), [#5801](https://github.com/AlexanderNenninger/sverify/issues/5801)).
- On DuckDB, a Delta source table partitioned by a column named `FILE` or `File`: the data file's path is stored in
  its place, from the first refresh on. Run such a node on Polars, which is right. A column named `file` is right on
  DuckDB, unless the table uses column mapping, and stops on Polars
  ([#5801](https://github.com/AlexanderNenninger/sverify/issues/5801), [#5742](https://github.com/AlexanderNenninger/sverify/issues/5742)).

#### Nodes that share a source which drops old rows

If a job stores several nodes over one `from_query` source that stops
returning old rows, a restart that finds new rows computes every node after the
first again, from what the source returns now. The rows it no longer returns
are lost from those tables, and only the refresh report says so (`rebuilt from
what … returns now`). `sv.group` doesn't prevent it. Give each node a source
object of its own: `from_query(…)` once per node
([#5412](https://github.com/AlexanderNenninger/sverify/issues/5412),
[#5605](https://github.com/AlexanderNenninger/sverify/issues/5605)). Over
`from_files`, a restart after a file was removed does the same to every node,
also with a source of its own: keep the files that were read. 0.11.0, 0.12.0
and 0.12.1 have the same limit, and 0.11.0's report doesn't say that rows are gone.

#### Tuples from your own source can land in the wrong column

If your own versioned source (the `VersionedSource` protocol) changes the order of its columns and passes new
rows as tuples to `SourceBatch.from_changes`, values can land in the wrong column
([#5712](https://github.com/AlexanderNenninger/sverify/issues/5712)). Where the types match, nothing fails.

Pass the rows as an Arrow table, whose columns are matched by name, or keep the tuples in the order of the
first version. To repair the node's table, start the job again with a new sink, and
keep the old table until you have compared the two.

#### `StaticSource.apply` can delete another `float32` row

`StaticSource.apply` rounds a delete to `float32` where the column has that type. A value that `float32`
can't hold can then delete a neighbouring row: a delete of 16777217.0 removes the row 16777216.0
([#5713](https://github.com/AlexanderNenninger/sverify/issues/5713)). It should raise `no such row`.

Leave out such values, or declare the column `float64`. To repair the source, insert the lost row again with
`apply(Changes(inserts=…))`; the node's table then has it too.

#### Two threads that change one `StaticSource` can lose a change

If two threads call `apply` on the same `StaticSource` at the same time, one of the changes can be missing from
the source although the node's table has it ([#5716](https://github.com/AlexanderNenninger/sverify/issues/5716)).

Hold one lock around each `apply`. To repair it, insert the missing row again, and then write a new node over
the same source to the same sink. Without the new node, the row is in the table twice.
