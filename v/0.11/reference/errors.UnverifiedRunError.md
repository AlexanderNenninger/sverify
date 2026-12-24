## errors.UnverifiedRunError


A run or refresh of a plan that is not proved, refused.


Usage

``` python
errors.UnverifiedRunError(
    report,
    route,
)
```


Import it from `sverify.errors`. It is a [VerificationError](errors.VerificationError.md#sverify.errors.VerificationError), so `except VerificationError` catches every "not proved", and a [RouteError](errors.RouteError.md#sverify.errors.RouteError), as the refusal was before 0.6. `run(..., unverified=True)` or `refresh(unverified=True)` runs the plan anyway, and `transform(on_unproved="warn")` makes a node's refreshes do so.


## Attributes


`report`  
The [Report](Report.md#sverify.Report) that is not proved.

`route`  
The refused [Route](types.Route.md#sverify.types.Route), whose [reason](types.Postcondition.md#sverify.types.Postcondition.reason) says what was not proved.
