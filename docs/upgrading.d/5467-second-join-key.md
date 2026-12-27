A stored node is computed again once at its first refresh if its SQL joins on a
second key with a function, in the `ON` of a join or in a correlated `EXISTS` or
`IN`: `trim`, `ltrim`, `rtrim`, `||`, `length`, `replace`, `coalesce`, `nullif`,
or a cast of a number to a double or to text. An example is
`t JOIN u ON t.f = u.f AND trim(t.s) = trim(u.s)`. Its rows are the same, and
the join is hashed from then on. You don't have to change anything
([#5467](https://github.com/AlexanderNenninger/sverify/issues/5467)).
