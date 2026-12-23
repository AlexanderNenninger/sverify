### Ibis: `include_null=True` in `collect`, `first` and `last`, and `flatten()`

`collect(include_null=True)`, `first(include_null=True)` and `last(include_null=True)`
are read as aggregates now, with the NULLs kept, as Ibis on DuckDB computes them. Of a
decimal column the three stay refused
([#505](https://github.com/AlexanderNenninger/sverify/issues/505),
[#2156](https://github.com/AlexanderNenninger/sverify/issues/2156)).

`flatten()` of a list of lists is read too, as the SQL form was. It joins one level: NULL
lists inside are left out, NULL elements stay, and a NULL list gives NULL. It and
`collect(include_null=True)` run on DuckDB only
([#348](https://github.com/AlexanderNenninger/sverify/issues/348)).
