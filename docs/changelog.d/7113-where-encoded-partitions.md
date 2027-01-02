### A `where` on a partitioned Delta source keeps all its rows

A `DeltaSource` with a `where` left out the rows of each partition whose value is encoded in the files' paths, such as a timestamp, or text with a space, `%`, `/`, `:` or a letter like `é`. A table partitioned by a timestamp gave only the rows where it is NULL. This happened without an error where sverify reads the table through delta-rs, as it does for every table partitioned by a timestamp. Now those rows are read ([#7113](https://github.com/AlexanderNenninger/sverify/issues/7113)).

Releases 0.2.0 to 0.13.3 have the fault. You are affected if a stored node reads such a table with a `where`. After the upgrade, new changes are read correctly, but rows that are missing already stay missing: write the node to a new sink, which computes it in full.
