### A semi join doesn't store a match twice after a restart

An Ibis `semi_join` could store a row twice after a restart, if its source no
longer returned an old row (`from_query` or `from_files`), the node left the
join's key out, and a new row had the same key. Such a refresh now raises
`SinkKept`, as the same query with `IN` or `EXISTS` in SQL did. An `anti_join`
stopped with an unclear `ValueError` there, and now raises `SinkKept` too
([#6284](https://github.com/AlexanderNenninger/sverify/issues/6284)).

To find rows that an earlier release stored twice, look for duplicates in the
sink of a node with such a join.
