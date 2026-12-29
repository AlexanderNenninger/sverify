## cli.discover()


Import the Python file at `path` and prove every contracted


Usage

``` python
cli.discover(path)
```


transform it applies, as `sverify check` does.

A transform applied to sources or nodes is proved on their schemas; one that is not proved, or whose precondition does not follow from the transform feeding it, is recorded instead of raising. A [refresh()](Node.refresh.md#sverify.Node.refresh) that runs at import raises (put it under `if __name__ == "__main__":`).


## Parameters


`path: str | Path`  
The file.


## Returns


`Discovery`  
A [Discovery](cli.Discovery.md#sverify.cli.Discovery): the applications ([checked](types.Postcondition.md#sverify.types.Postcondition.checked)), with their reports and

the file's variables that hold their nodes; the transforms it

never applies (`unchecked`); and what stopped the import, if

anything ([error](types.Issue.md#sverify.types.Issue.error)).


## Raises


`FileNotFoundError`  
There is no file at `path`.

`UsageError`  
`path` is not a `.py` file; [discover](cli.discover.md#sverify.cli.discover) reads no SQL file or dbt project.
