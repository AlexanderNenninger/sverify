### Two threads can change one `StaticSource`

When two threads called `apply` on the same `StaticSource` at once, one of the two changes
could be lost from its table without an error, while a node reading the source got both. The
source now takes one change at a time
([#5699](https://github.com/AlexanderNenninger/sverify/issues/5699)).
