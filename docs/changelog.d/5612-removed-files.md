### A file that was read can be archived without its rows leaving the table

If a file that a `from_files` source had read was removed, the next restart computed its stored nodes from the files that were left, and their tables lost the rows of that file, with only a warning ([#5612](https://github.com/AlexanderNenninger/sverify/issues/5612)). The nodes now go on from their stored rows, and the refresh report counts the removed files. A refresh that needs them stops, writes nothing and names them. A file that comes back isn't read twice.
