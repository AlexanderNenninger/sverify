### A node's columns follow a schema change of its source

When a source's schema changes, a refresh computes a node without a contract over the new one. `node.schema`, `node.internal_plan` and the node's OpenLineage events still gave the columns that the node was built with ([#5932](https://github.com/AlexanderNenninger/sverify/issues/5932)). They now give the new ones.
