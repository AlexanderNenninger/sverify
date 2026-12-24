## cli.junit()


JUnit XML: a suite per key, a case per entry.


Usage

``` python
cli.junit(suites)
```


## Parameters


`suites: Mapping[str, Iterable[Mapping[str, Any]]]`  
The cases of each suite, by the suite's name. A case has a [name](io.Secret.md#sverify.io.Secret.name), a [status](Node.status.md#sverify.Node.status) (`"passed"`, `"failed"` or `"skipped"`), a [message](types.Issue.md#sverify.types.Issue.message) for the other two and the [text](types.Needed.md#sverify.types.Needed.text) of a failure.


## Returns


`str`  
The document.
