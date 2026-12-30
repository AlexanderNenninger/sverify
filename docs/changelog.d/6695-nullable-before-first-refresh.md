### A source column that allows NULL before a node's first refresh

If a `NOT NULL` source column started to allow NULL after the node was made and before its first refresh went through, the
sink's column stayed `NOT NULL`, and each refresh stopped once a NULL came
([#6695](https://github.com/AlexanderNenninger/sverify/issues/6695)). On Polars and Spark a new job over the sink stopped
too. The sink's column now allows NULL, and the node goes on. A contract that says the column is never NULL still stops
the refresh, with a `PostconditionError`. No wrong rows were stored.
