## types.PlannedCondition


A row condition read from a Substrait export ([Report.from_substrait](Report.from_substrait.md#sverify.Report.from_substrait)):


Usage

``` python
types.PlannedCondition(
    text,
    plan,
    _index=None,
)
```


its label, and the plan the checker wrote for it, a column that is TRUE where a row meets it. A run checks it by running that plan on its engine ([Report.check_inputs](Report.check_inputs.md#sverify.Report.check_inputs)).


## Parameter Attributes


`text: str`  
The condition's label, as the export wrote it.

`plan: str`  
The plan, as protobuf JSON in Lean's form.

`_index: int | None = None`  
Its position among the [requires](ContractedTransform.md#sverify.ContractedTransform.requires) plans of the request [Report.from_substrait](Report.from_substrait.md#sverify.Report.from_substrait) checked, by which a run checks it (ruling 482, amendment K, M1).
