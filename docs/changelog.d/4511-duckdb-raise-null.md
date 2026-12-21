### Guards stay NULL on NULL input, and a plan's raise always raises

A run-time check in DuckDB SQL now gives NULL where the value it checks is NULL, as the reference does and as Spark's SQL already did. A guard whose condition didn't exclude NULL used to raise there. A plan's own raise, and a lowered function's, now raises on a NULL input on DuckDB and Spark as the reference does, where Spark's SQL used to give NULL ([#4511](https://github.com/AlexanderNenninger/sverify/issues/4511)).
