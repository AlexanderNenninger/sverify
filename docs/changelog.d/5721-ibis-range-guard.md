### An Ibis `range` window over an integer key needs a bound on its key

An Ibis window with a `range` frame and an offset over an integer key, such as
`ibis.range_window(preceding=1, following=0, order_by="k")`, was proved although its run
could stop: the engine computes the frame's bound in the key's type, which a key at the end
of the type leaves
([#5721](https://github.com/AlexanderNenninger/sverify/issues/5721)). The report now gives
the possible runtime error and suggests a bound on the key, as it does for the same query in
SQL. With the bound, such as `requires={"r": [_.k.between(0, 1000)]}`, it's proved again.
The bound is needed even if a later step drops the window's column, as in `m.select("id")` or
`m.count()`.
Frames over rows, timestamps and dates, and `range` frames without an offset, don't change.

This stops working: `Report.to_substrait` no longer exports any Ibis query with a `range`
frame and an offset over an integer key, even where a bound on the key proves it. The plan
carries the check, which Substrait has no function for. The same query in SQL was already
refused ([#6165](https://github.com/AlexanderNenninger/sverify/issues/6165)).

Polars now runs such a frame from SQL too. It refused every one with an offset over an
integer key. Where a key's bound leaves its type, the run stops on Polars as on DuckDB. A
key that the query itself makes narrower than 64 bits, such as `CAST(k AS INTEGER)`, is
still refused there.

In SQL, `sum`, `min`, `max`, `avg`, `first_value` and `last_value` of a `DECIMAL` over such a
frame are now read too, as are `min` and `max` of a timestamp with a time zone or in
nanoseconds. They were refused.

A filter whose condition is a `CASE`, or a function of comparisons with literals, no longer
makes a result with a `min` or `max` of doubles count as undetermined.
