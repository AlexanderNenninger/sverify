### A view with a binary or map column says where its state is added up

No plan adds up the state of a maintained view with a binary or map column,
since sverify never compares such a column
([D67](decisions.md#d67-opaque-columns-a-kind-with-no-operations)).
The refresh adds the state up in the driver's memory and now says so with a
`SverifyWarning` that names the view, the column and its type. On a Spark
cluster or Spark Connect session, where that would pull the whole state
through the driver, the view is refused before any row is read. Spark refuses
a maintained view with a map column on any session, naming the column, since
Spark compares no map values
([#3906](https://github.com/AlexanderNenninger/sverify/issues/3906), ruling 438).
