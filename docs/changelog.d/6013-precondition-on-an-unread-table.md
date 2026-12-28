### A transform with a precondition on a table it does not read verifies

A transform that takes a table, has a precondition on it and does not read it raised a bare `KeyError`. The proof now takes that table's schema, as it already did for the target of `references()` ([#6013](https://github.com/AlexanderNenninger/sverify/issues/6013)).
