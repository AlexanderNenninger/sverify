### Snowflake's lowering refuses the functions its writer never writes

The checker's Snowflake lowering no longer proves a translation for the
functions the Snowflake writer refuses: the elementary functions and `LOG(b, x)`,
`ROUND` half to even, `overflow` = `SILENT` or `SATURATE`, time zones, a date as
a timestamp, a timestamp's microseconds, a decimal's text, rounding and
widening, lists, `md5`, `sha256`, `regexp_extract`, `regexp_replace` and the
black boxes. It refuses them, as the writer does
([#4932](https://github.com/AlexanderNenninger/sverify/issues/4932)).
