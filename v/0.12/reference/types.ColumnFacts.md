## types.ColumnFacts


What the checker proved about one output column (`Report.facts`), as


Usage

``` python
types.ColumnFacts(
    nullable,
    lower=None,
    upper=None,
    _text="",
)
```


data. `str()` gives it in words: "an integer ≥ 1".


## Parameter Attributes


`nullable: bool`  
Whether the column may be NULL; False where the checker proves it never NULL, as `Report.output` types it.

`lower: Any = None`  
A bound every non-NULL value is at least (`col IS NULL OR col >= lower` holds), in the column's Python type (`int`, `Decimal`, `float`, `date`, `datetime`, `timedelta`); None where the checker proves none the type does not. A double column gets a finite bound only.

`upper: Any = None`  
A bound every non-NULL value is at most, as [lower](types.ColumnFacts.md#sverify.types.ColumnFacts.lower).

`_text: str = ``""`
