## engines.plan.rename_tables()


Rename the named tables a plan (parsed, `json.loads`) reads, in place:


Usage

``` python
engines.plan.rename_tables(
    plan,
    names,
)
```


a table named in `names` takes its value, others keep theirs.
