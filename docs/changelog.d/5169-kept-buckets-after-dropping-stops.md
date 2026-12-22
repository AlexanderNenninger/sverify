### A node that stops dropping time buckets keeps the final ones in its sink

After you add a `max_rows` to a node over a source with `arrives_within`, or remove
the `arrives_within`, the node no longer drops its final buckets. The source's next
expiry then deleted the earlier final buckets from the sink, or replaced a row by one
computed from what the source had left. Such a refresh now raises a `ValueError` and
writes nothing ([#5169](https://github.com/AlexanderNenninger/sverify/issues/5169)).
