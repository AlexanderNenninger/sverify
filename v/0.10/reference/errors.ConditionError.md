## errors.ConditionError


Conditions of [requires](ContractedTransform.md#sverify.ContractedTransform.requires) or `ensures` that sverify cannot read: a


Usage

``` python
errors.ConditionError(errors)
```


column the table or the result does not have, SQL outside what the lift reads, a construct outside the model, an Ibis condition that does not type-check or names a column the table lacks. [verify](verify.md#sverify.verify) reads every condition before it proves anything and raises once, naming all of them; the query itself is not refused. Fix or drop those conditions. [sverify.errors.ConditionError](errors.ConditionError.md#sverify.errors.ConditionError).


## Attributes


`errors`  
Each unreadable condition, by its label, with its own refusal (an [UnsupportedError](errors.UnsupportedError.md#sverify.errors.UnsupportedError); its message says why).
