## errors.ConditionError


Conditions of [requires](ContractedTransform.md#sverify.ContractedTransform.requires) or `ensures` that sverify cannot read: a


Usage

``` python
errors.ConditionError(failures)
```


column the table or the result does not have, SQL outside what the lift reads, a construct outside the model, an Ibis condition that does not type-check or names a column the table lacks. [verify](verify.md#sverify.verify) reads every condition before it proves anything and raises once, naming all of them; the query itself is not refused. Fix or drop those conditions. [sverify.errors.ConditionError](errors.ConditionError.md#sverify.errors.ConditionError).


## Attributes


`failures`  
Each unreadable condition, with its side, table and position ([ConditionFailure](errors.ConditionFailure.md#sverify.errors.ConditionFailure)), in the order they were given.

`errors: dict[str, UnsupportedError]`  
Each unreadable condition's refusal by its label, derived from [failures](types.Route.md#sverify.types.Route.failures). It keeps one error per label, the last; two conditions with one label, such as a table's and the result's, each have their own entry in [failures](types.Route.md#sverify.types.Route.failures).
