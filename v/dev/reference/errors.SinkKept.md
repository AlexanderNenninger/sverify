## errors.SinkKept


A refresh would replace a sink that may hold the only copy of its rows,


Usage

``` python
errors.SinkKept(
    message,
    rows=None,
)
```


and writes nothing (#5136, \#5137). Its message holds no row of the data, so that `sverify refresh` shows it; [rows](io.Fact.md#sverify.io.Fact.rows) has some of them, where sverify has read them.
