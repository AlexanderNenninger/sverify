## profiles.probed_footer_type()


The types the Parquet writer facts probe for footer bounds


Usage

``` python
profiles.probed_footer_type(t)
```


(`python/scripts/probes/parquet_writer_bounds.py`): integers, doubles, strings, booleans, dates, microsecond timestamps and decimals. A runtime's [footer_bounds](profiles.Runtime.md#sverify.profiles.Runtime.footer_bounds) takes at most these.
