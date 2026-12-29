## cli.sarif()


A SARIF 2.1.0 log with one run: sverify's rules (its codes, with


Usage

``` python
cli.sarif(
    findings,
    *,
    version,
    tool="sverify",
    fixes=None,
)
```


`explain`'s text) and one result per finding.


## Parameters


`findings: Iterable[Mapping[str, Any]]`  
As [github](cli.github.md#sverify.cli.github) takes them.

`version: str`  
The tool's version.

`tool: str = ``"sverify"`  
The tool's name in the log.

`fixes: Mapping[str, list[tuple[int, int, str]]] | None = None`  
The edits that place each transform's needed preconditions, by transform: the first [needs](Report.needs.md#sverify.Report.needs) result of the transform carries them as a SARIF fix.


## Returns


`str`  
The log as JSON text.
