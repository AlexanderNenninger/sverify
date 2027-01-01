### Aggregates and `distinct()` keep only the columns they read

A node that aggregates, removes duplicates, or keeps rows by a semi or anti join copies only the
columns it reads of a source, also where its plan names more
([#6584](https://github.com/AlexanderNenninger/sverify/issues/6584)). So an Ibis
`t.select("id").distinct()` over an Iceberg table goes on where pyiceberg would lose a `NULL` in
another column.
