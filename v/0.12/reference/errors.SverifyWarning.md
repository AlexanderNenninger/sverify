## errors.SverifyWarning


The base of every warning sverify issues. In a CI job,


Usage

``` python
errors.SverifyWarning()
```


`warnings.filterwarnings("error", category=SverifyWarning)` (or pytest's `-W error::sverify.errors.SverifyWarning`) turns each into a failure, and nothing else.
