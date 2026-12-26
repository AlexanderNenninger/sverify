### Tuples of an own source's batch are read in the batch's column order

A source you write that returns tuples from `changes`, and whose newer version lists its columns in another order, had its tuples read in the order the pipeline recorded, so two columns swapped. They are read in the batch's own schema now.

sverify can't find a sink that took such a batch: it holds two swapped columns in those rows, and nothing in its record says which. `refresh(audit=True)` doesn't check this. Under this release a restart either repairs the table or stops with `SinkKept` and writes nothing. To compute one again, write the node to a new sink, and keep the old table until you've compared them ([#5712](https://github.com/AlexanderNenninger/sverify/issues/5712)).
