### Known issue: tuples from your own source can land in the wrong column

If your own versioned source (the `VersionedSource` protocol) changes the order of its columns and passes new
rows as tuples to `SourceBatch.from_changes`, values can land in the wrong column
([#5712](https://github.com/AlexanderNenninger/sverify/issues/5712)). Where the types match, nothing fails.

Pass the rows as an Arrow table, whose columns are matched by name, or keep the tuples in the order of the
first version. To repair the node's table, delete its rows and start the job again.
