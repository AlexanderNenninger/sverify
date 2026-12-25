### A row that a source returns again isn't lost from the second node

If a row of a `from_query` or `from_files` source was away when a restarted job read the source for one node, and back when it refreshed the next, that node was computed from the read without the row, and lost it without a word ([#5605](https://github.com/AlexanderNenninger/sverify/issues/5605)). The refresh now stops with `SinkKept`, writes nothing, and asks for another run, which reads the source again.
