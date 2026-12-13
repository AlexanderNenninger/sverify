## openlineage.Assertion


A check another job ran on a dataset: checked evidence, never proof.


Usage

``` python
openlineage.Assertion(
    assertion,
    success,
    column,
    producer,
    job,
)
```


## Attributes


`assertion: str`  
What was checked (`not_null`, a condition's text, …).

`success: bool`  
Whether it passed.

`column: str | None`  
The column it is on, or None for the whole dataset.

`producer: str`  
The `producer` of the event that reported it.

`job: str`  
The job that ran it, as `namespace/name`.
