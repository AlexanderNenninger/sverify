### Known issue: two threads that change one `StaticSource` can lose a change

If two threads call `apply` on the same `StaticSource` at the same time, one of the changes can be missing from
the source although the node's table has it ([#5716](https://github.com/AlexanderNenninger/sverify/issues/5716)).

Hold one lock around each `apply`. To repair it, insert the missing row again, and then write a new node over
the same source to the same sink. Without the new node, the row is in the table twice.
