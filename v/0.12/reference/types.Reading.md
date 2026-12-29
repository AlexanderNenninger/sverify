## types.Reading


The SQL front-end that read a dialect's text (`Report.sql_front_ends`).


Usage

``` python
types.Reading(
    dialect,
    package,
    version,
    assumes,
)
```


The front-end decides what the SQL means, so a result names who read it (`docs/trusted-base.md`).


## Parameter Attributes


`dialect: str`  
The dialect's name, as `sverify.sql(dialect=)` takes it.

`package: str`  
The distribution that provides the front-end.

`version: str | None`  
That distribution's version; None where it is not installed as one.

`assumes: str`  
The engine version and settings the reading assumes ([SQLFrontEnd.assumes](profiles.SQLFrontEnd.md#sverify.profiles.SQLFrontEnd.assumes)); empty where it states none.
