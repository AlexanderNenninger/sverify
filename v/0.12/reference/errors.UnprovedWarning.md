## errors.UnprovedWarning


A transform with `on_unproved="warn"` is built although its contract


Usage

``` python
errors.UnprovedWarning(
    message,
    report=None,
)
```


is not proved; its refreshes run unverified ([UnverifiedRunWarning](errors.UnverifiedRunWarning.md#sverify.errors.UnverifiedRunWarning)).


## Attributes


`report`  
The [Report](Report.md#sverify.Report) that is not proved.
