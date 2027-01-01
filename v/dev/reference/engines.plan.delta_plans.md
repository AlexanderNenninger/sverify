## engines.plan.delta_plans()


Ask Lean for the weighted delta plan of a Substrait JSON plan; its


Usage

``` python
engines.plan.delta_plans(plan_json)
```


output is the change to the view.

The delta plan reads the view's input tables `t` at their old contents and their changes as tables `t$delta`, which have the columns of `t` and an extra `__weight` column (+1 for an inserted row, -1 for a deleted one). Its output has the view's columns and a weight column likewise: the last one, also where the view has a column of that name.


## Parameters


`plan_json: str`  
A Substrait plan as protobuf JSON, as [sverify.engines.plan.substrait_json](engines.plan.substrait_json.md#sverify.engines.plan.substrait_json) or a node's [plan](io.Stored.md#sverify.io.Stored.plan) write it.


## Returns


`list[str]`  
The delta plan, a Substrait JSON plan in Lean's written form, as a

one-item list. A checker older than 0.8 printed several plans whose

outputs add up to the change; callers concatenate the outputs.


## Raises


`sverify.errors.NotIncrementalError`  
The plan has an operator without a verified delta rule.

`ValueError`  
The checker rejects the plan, or a table or a column of a table has a name that the changes use.
