### A transform checks the inputs it actually reads

A transform's inputs are checked against the tables it reads
([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475)):

- An input the function takes by default has its `requires` checked like a
  given one.
- An Ibis table taken before `Connection.put` replaced the table with another
  schema is refused, since its proof would rest on the old schema.
- A table format's metadata facts are dropped with the table, so a
  replacement never inherits them.
- A postcondition's `nullable` follows the facts the report keeps.
