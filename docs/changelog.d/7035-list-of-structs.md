### A list of a table's struct and a built one runs on Polars

A list such as `ibis.array([t.s, ibis.literal({"x": 9}, type="struct<x: int64>")])` stopped on Polars with an error of its own, under a `proved` report. It now has the field names of the table's struct ([#7035](https://github.com/AlexanderNenninger/sverify/issues/7035)).
