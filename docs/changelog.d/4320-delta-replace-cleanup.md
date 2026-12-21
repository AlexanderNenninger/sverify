### A Delta replace whose CHECK fails to commit keeps its rows

A native replace of a Delta sink commits the engine's files, then adds the
CHECK constraints the table lacks. When that second commit failed, sverify
removed the files the first commit had already put in the table, and every
read of the table then failed. It now removes the files only when their own
commit fails. The next refresh adds the CHECK
([#4320](https://github.com/AlexanderNenninger/sverify/issues/4320)).
