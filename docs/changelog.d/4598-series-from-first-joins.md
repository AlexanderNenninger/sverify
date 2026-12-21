### A FROM-first query that joins onto a series is refused, not read without its joins

The SQL lift dropped the joins of `FROM range(1) a, orders b SELECT …`, so the count came out wrong. It's now refused, as a FROM-first query with joins onto a plain table already was ([#4598](https://github.com/AlexanderNenninger/sverify/issues/4598)).
