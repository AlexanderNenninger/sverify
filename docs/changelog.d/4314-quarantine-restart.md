### A restart writes the quarantine table again when its rows differ

A restarted job compares the rows of the quarantine table with the rows it sets
aside. Before, it compared only the source versions and the number of rows. With
another quarantine condition that set aside as many rows, the node's own table
was right and the quarantine table kept the old condition's rows. Rows that
another writer had changed stayed changed as well
([#4314](https://github.com/AlexanderNenninger/sverify/issues/4314)).

A quarantine table that already holds the wrong rows is corrected by the next
restart.
