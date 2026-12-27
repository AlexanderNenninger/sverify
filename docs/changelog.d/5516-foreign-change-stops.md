### Another tool's change to a stored node's table no longer costs rows

When another tool changed the rows of a node's Delta or Iceberg table, the next restart computed the node again and replaced the table. Over a source that had dropped old rows, those rows were lost without a message ([#5516](https://github.com/AlexanderNenninger/sverify/issues/5516)). The refresh now stops with `SinkKept`, writes nothing and names the other tool's commit, unless the source still gives every row that sverify had stored. To go on, write the node to a new sink, or move the table away and refresh again.
