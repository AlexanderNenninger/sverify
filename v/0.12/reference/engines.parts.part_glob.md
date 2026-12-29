## engines.parts.part_glob()


The pattern of a part's files in its directory `path`, a glob that


Usage

``` python
engines.parts.part_glob(
    path,
    files="*.parquet",
)
```


Python and DuckDB both read: the directory's own `[`, `*` and `?` are escaped, so a state location named with them still finds its files (#4321).
