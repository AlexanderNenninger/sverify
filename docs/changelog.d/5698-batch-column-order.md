### Tuples of an own source's batch are read in the batch's column order

A source you write that returns tuples from `changes`, and whose newer version lists its columns in another order, had its tuples read in the order the pipeline recorded, so two columns swapped. They are read in the batch's own schema now. A sink that took such a batch holds two swapped columns in those rows, and a refresh doesn't repair them: write the node to a new sink, and keep the old table until you've compared them ([#5698](https://github.com/AlexanderNenninger/sverify/issues/5698)).
