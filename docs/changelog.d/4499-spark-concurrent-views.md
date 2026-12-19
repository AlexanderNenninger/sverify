### Spark runs on separate threads read their own tables

Two threads that ran a plan over tables of the same name on one Spark session
could resolve their SQL against each other's rows: one registered its view, the
other replaced it, and the first then read the replacement. A run now registers
its views and analyses its SQL under one lock
([#4499](https://github.com/AlexanderNenninger/sverify/issues/4499)).
