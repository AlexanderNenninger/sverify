### `verify` proves a transformation fewer times

`verify` no longer proves a transformation a second time only to search for counterexamples: the first proof's report gets them, so a contract with an unproved postcondition and nothing to infer takes one proof instead of two. An inferred `IS NOT NULL` precondition is proved once where every one of them proves its postcondition. Reports are unchanged ([#3587](https://github.com/AlexanderNenninger/sverify/issues/3587)).
