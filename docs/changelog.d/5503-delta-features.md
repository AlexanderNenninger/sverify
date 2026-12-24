### A new timestamp column no longer breaks a Delta table

0.12.0 made a local Delta table unreadable when a node's changed query gave it a timestamp column without a time zone: the table lacked the feature `timestampNtz`, and neither sverify nor deltalake could open it ([#5503](https://github.com/AlexanderNenninger/sverify/issues/5503)). The same held for such a timestamp in a map, and for one in nanoseconds. 0.11.0 wrote these tables right, and so does this release. No rows were lost: the issue shows how to repair a table that 0.12.0 left behind.
