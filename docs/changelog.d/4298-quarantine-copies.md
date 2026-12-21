### Quarantine keeps every copy of a row set aside under two keys

A row that breaks two `unique` conditions set aside with `on_violation` now
keeps all its copies in the quarantine. Before, the second key's entry
replaced the first's, a copy was lost, and once the keys cleared the node
could drop a row the source still held
([#4298](https://github.com/AlexanderNenninger/sverify/issues/4298)).
