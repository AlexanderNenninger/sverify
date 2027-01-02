### An engine's manifest says what tracks a refused function

A package that ships a manifest can now say why its engine refuses a function and where a user reads on.
Each entry of `functions.refused` has a `name`, a `reason`, the facts that show it (`ids`) and the issue that
tracks it (`issue`). The refusal then links the issue or names the facts. This is schema 2 of the manifest, and sverify no
longer reads schema 1. `sverify manifest seal` also names the functions that only the manifest's `lowering`
refuses, since a plan that calls one still runs
([#6904](https://github.com/AlexanderNenninger/sverify/issues/6904)).
