SQL: where two tables in scope have one name in different schemas, a column written with its
schema, such as `cur.orders.k`, is refused. Give each table an alias and write the column with
it: `FROM cur.orders AS c` and `c.k`. Check any query of this form that an earlier release
called `proved` ([#7036](https://github.com/AlexanderNenninger/sverify/issues/7036)).
