### A copy that is deleted after a refresh stopped isn't counted again

A source of your own added a copy of a row in a refresh whose write stopped, and deleted a copy before the restart. With
`on_violation="quarantine"` and a unique key, the quarantine then listed one copy too many. When the source later
deleted the others too, the sink kept the row without an error
([#6681](https://github.com/AlexanderNenninger/sverify/issues/6681)). The restarted job now counts the copies as the
source has them.

A sink that an earlier release left with such a row isn't repaired. Delete the row from the sink, or write the node to a
new sink if the source still has all its rows.
