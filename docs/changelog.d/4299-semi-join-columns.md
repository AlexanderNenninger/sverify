### A semi join that reorders its columns keeps each value under its name

An incremental semi or anti join whose output reorders, drops or renames the
left input's columns, such as `l.semi_join(r, ...).select("b", "a")`, now
keeps each value under its own name. Before, the maintained rows carried the
left row in its original order under the new names
([#4299](https://github.com/AlexanderNenninger/sverify/issues/4299)).
