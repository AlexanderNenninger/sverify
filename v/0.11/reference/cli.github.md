## cli.github()


One workflow command per finding: `::error file=…,line=…,title=…::…`,


Usage

``` python
cli.github(findings)
```


which GitHub shows as an annotation on a pull request's lines.


## Parameters


`findings: Iterable[Mapping[str, Any]]`  
What is wrong, one mapping each, with the keys of a finding in `cli.schema.json` ([code](types.Needed.md#sverify.types.Needed.code), `level`, [message](types.Issue.md#sverify.types.Issue.message), `item`, [line](types.Meaning.md#sverify.types.Meaning.line), [counterexample](types.Postcondition.md#sverify.types.Postcondition.counterexample)) and the `file` it is in.


## Returns


`str`  
The commands, one per line.
