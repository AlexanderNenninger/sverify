### A source whose column no longer allows NULLs

If a `StaticSource` was replaced by a table whose column allows no `NULL`, and a row that the
job had read held one, the refresh stopped with a `ValueError` until you restarted the job
([#5698](https://github.com/AlexanderNenninger/sverify/issues/5698)). The row is now deleted
like any other that the new table lacks.
