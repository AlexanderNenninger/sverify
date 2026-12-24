### A join with a function on its second key is hashed again

A join such as `t.f = u.f AND trim(t.s) = trim(u.s)` compared every pair of rows
that agree on the first key: 50 seconds for 20,000 rows on each side, where
DuckDB takes 0.003 for the query itself. `trim`, `ltrim`, `rtrim`, `||`,
`length`, `replace`, `coalesce`, `nullif` and a cast of a number to a double or
to text no longer need a guard in the `ON` of a join in SQL or in a correlated
`EXISTS`, so such a key is hashed like a column. A stored node with such a join
is computed again once ([#5467](https://github.com/AlexanderNenninger/sverify/issues/5467)).
