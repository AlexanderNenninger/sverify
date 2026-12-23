A stored node is computed again once if its Ibis query calls `re_search`,
`re_extract` or `re_replace` with a `-` that starts or ends a character class, as in
`t.phone.re_search("^[a-z0-9-]+$")`. Sverify now stores that pattern as
`[a-z0-9\-]`, which matches the same text, so the node's plan reads as changed.
Its sources are read in full at the first refresh, and its sink is written in full.
SQL nodes don't change
([#4656](https://github.com/AlexanderNenninger/sverify/issues/4656)).

The refresh raises a `ValueError`, and writes nothing, where only the sink still holds
the node's final time buckets. Write such a node to a new sink, and keep the old one as
the record of the earlier buckets.
