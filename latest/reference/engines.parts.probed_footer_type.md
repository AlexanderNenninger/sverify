## engines.parts.probed_footer_type()


The types the Parquet writer facts probe for footer bounds


Usage

``` python
engines.parts.probed_footer_type(t)
```


(`python/scripts/probes/parquet_writer_bounds.py`): integers, doubles, strings, booleans, dates, microsecond timestamps and decimals. A store's [footer_bounds](engines.Store.md#sverify.engines.Store.footer_bounds) takes at most these.
