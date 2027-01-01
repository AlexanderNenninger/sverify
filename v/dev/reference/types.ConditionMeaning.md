## types.ConditionMeaning


The verdict on one postcondition under an engine's own profile


Usage

``` python
types.ConditionMeaning(
    proved,
    tainted_by=(),
    without_assumed=False,
)
```


([Postcondition.meaning](types.Postcondition.md#sverify.types.Postcondition.meaning)).


## Parameter Attributes


`proved: bool`  
It holds in every result the engine's profile allows: no option that the profile leaves open can move a column it reads, or the rows. Never true where the postcondition isn't [proved](types.Postcondition.md#sverify.types.Postcondition.proved). It counts on the report's assumed checks (`Report.assumed`) unless [without_assumed](types.Postcondition.md#sverify.types.Postcondition.without_assumed), and says nothing where the engine raises, since there is no result.

`tainted_by: tuple[str, …] = ()`  
Where the portable semantics proves it and the profile does not: the open options that reach it. Empty where the checker names none, such as for an open sort order, which reaches the whole plan ([Meaning.open](types.Meaning.md#sverify.types.Meaning.open)).

`without_assumed: bool = ``False`  
It holds whatever happens at the report's assumed issues ([Postcondition.without_assumed](types.Postcondition.md#sverify.types.Postcondition.without_assumed)).
