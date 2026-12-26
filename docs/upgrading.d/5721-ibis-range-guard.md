An Ibis window with a `range` frame and an offset over an integer key, such as
`ibis.range_window(preceding=1, following=0, order_by="k")`, is no longer proved without a
bound on the key, since the run can overflow at the end of the key's type. State the bound
your keys have, such as `requires={"r": [_.k.between(0, 1_000_000)]}`; the report
suggests one.
`Report.to_substrait` no longer exports any Ibis query with such a frame, even where a bound
on the key proves it ([#6165](https://github.com/AlexanderNenninger/sverify/issues/6165)).
`Report.to_sql` still writes it for an engine.

A stored node with such a window is computed again once, since its plan has the new check.
Its sources are read in full at the first refresh, and its sink is written in full. SQL
nodes don't change
([#5721](https://github.com/AlexanderNenninger/sverify/issues/5721)).

The refresh raises `SinkKept`, and writes nothing, where the sink holds rows that the
sources no longer give, such as those of a table that purges its old rows. Write such a
node to a new sink, and keep the old one as the record of the earlier rows.
