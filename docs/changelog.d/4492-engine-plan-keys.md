### Engine plans find escaped aggregate keys

A plan whose JSON spells a relation key with a `\u` escape gets its engine's aggregate shims, as the same plan written plainly does. `to_sql`'s `deterministic` is now documented as covering sorts as well as windows ([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492)).
