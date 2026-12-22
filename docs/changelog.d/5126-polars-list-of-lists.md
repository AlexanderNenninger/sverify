### Polars no longer flattens a list of lists

In 0.11.0, a verified plan run on Polars could return wrong lengths or drop rows, with no error. A list built from other lists, such as `[a, b]` of two list columns or of two collected lists, held their items instead of the lists. Its length was therefore wrong, and so was any filter on that length. Such a list now holds its lists, as on DuckDB.

Of the releases checked, only 0.11.0 is affected: 0.9.0, 0.10.0 and 0.10.1 refuse these plans on Polars. If you ran such a plan on Polars with 0.11.0, run it again. ([#5126](https://github.com/AlexanderNenninger/sverify/issues/5126))
