### Each SQL dialect states its own spellings and refusals

Each SQL dialect now states the functions it spells its own way and the ones it refuses (`Dialect.spellings`, `Dialect.refusals`), in place of per-engine entries in the core's function table ([#3611](https://github.com/AlexanderNenninger/sverify/issues/3611)). Snowflake's refusal of the bit shifts (not 64-bit) is now its dialect's. Spark's refusal of `atan2` names its reason, the sign of zero ([#3613](https://github.com/AlexanderNenninger/sverify/issues/3613)).
