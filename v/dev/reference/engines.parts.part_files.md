## engines.parts.part_files()


The Parquet files named `<prefix>...` that an engine wrote in `directory`. A write leaves at


Usage

``` python
engines.parts.part_files(
    directory,
    prefix="",
)
```


least one, also of no rows, so a directory that can't be read or lists none is an error (`OSError`), never an empty part (#5803).
