A SQL window with a `RANGE` frame and an offset over an integer key now needs a bound on the
key also where the query reads the window's value only on some rows: in a `CASE` branch, or
after an `AND` or `OR`. `CASE WHEN qty BETWEEN 0 AND 1000 THEN count(*) OVER (ORDER BY qty
RANGE BETWEEN 2 PRECEDING AND CURRENT ROW) END` was proved, but DuckDB computes the frame on
every row, and a key at the end of its type stopped the run. State the bound your keys have,
such as `requires={"t": ["qty BETWEEN 0 AND 1000"]}`, or filter the rows in a subquery below
the window.

A stored SQL node with any such frame, in a `CASE` or not, is computed again once, since the
check has another place in its plan. Its sources are read in full at the first refresh, and
its sink is written in full
([#6399](https://github.com/AlexanderNenninger/sverify/issues/6399)).

The refresh raises `SinkKept`, and writes nothing, where the sink holds rows that the
sources no longer give, such as those of a table that purges its old rows. Write such a
node to a new sink, and keep the old one as the record of the earlier rows.
