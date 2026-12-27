## Report.details()


The full text of the report: the preconditions and [needs](Report.needs.md#sverify.Report.needs), each


Usage

``` python
Report.details()
```


postcondition with its status, the semantics, the evidence for each engine, whether the checker is a development build, the manifests that engines from outside were loaded from, and the routes, as an auditor reads it. `str(report)` is the contract in plain words.
