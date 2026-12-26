An Ibis window with a `range` frame and an offset over an integer key, such as
`ibis.range_window(preceding=1, following=0, order_by="k")`, is no longer proved without a
bound on the key, since the run can overflow at the end of the key's type. State the bound
your keys have, such as `requires={"r": [_.k.between(0, 1_000_000)]}`; the report
suggests one.

A stored node with such a window is computed again once, since its plan has the new check.
Its sources are read in full at the first refresh, and its sink is written in full. SQL
nodes don't change
([#5721](https://github.com/AlexanderNenninger/sverify/issues/5721)).

The refresh raises a `ValueError`, and writes nothing, where only the sink still holds
the node's final time buckets. Write such a node to a new sink, and keep the old one as
the record of the earlier buckets.
