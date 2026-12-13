## sql.parse_plan()


Read a Substrait JSON plan (as a dict) into the model, as `parsePlan` does.


Usage

``` python
sql.parse_plan(
    plan,
    asof=(),
)
```


`asof`: the plan's as-of join sites, as the checker reports them (`asof_checks`, `Rel.asofSites`); `Plan.native` has those it can write as the dialect's ASOF JOIN.
