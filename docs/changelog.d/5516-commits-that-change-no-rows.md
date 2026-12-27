### A comment on a stored node's Delta table no longer makes it start over

A restarted job computed a node again after any commit by another tool that sverify didn't know by name, such as a table description or a column comment. Over a source that had dropped old rows, those rows were lost from the table ([#5516](https://github.com/AlexanderNenninger/sverify/issues/5516)). Sverify now reads from the commit itself whether it changed rows. After one that didn't, the node goes on from its record, whatever tool wrote it.
