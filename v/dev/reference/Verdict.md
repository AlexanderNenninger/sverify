## Verdict


What the checker proved about a transformation: [Report.verdict](Report.verdict.md#sverify.Report.verdict).


Usage

``` python
Verdict
```


A verdict is not a boolean: `bool(verdict)` raises `TypeError`, so that `assert report.verdict` cannot pass on [UNPROVED](Verdict.md#sverify.Verdict.UNPROVED). Compare with the value you expect.


## Attributes

| Name | Description |
|----|----|
| [PROVED](#PROVED) | Every postcondition holds on every result the portable semantics allows for the |
| [PROVED_WITH_CHECKS](#PROVED_WITH_CHECKS) | Every run that finishes satisfies the postconditions. A run stops where |
| [UNPROVED](#UNPROVED) | A postcondition is not proved, a run-time error is possible, a |

------------------------------------------------------------------------


#### PROVED


Every postcondition holds on every result the portable semantics allows for the


`PROVED=``"proved"`


transformation, and no run raises (`verdict_proved_sound`), except on a check a route lists ([Route.kept_checks](types.Route.md#sverify.types.Route.kept_checks)): an engine's arithmetic may have no value where the portable semantics has one, so a run may stop on it with the verdict standing (rulings 521 T and 578). On an engine they hold by its evidence line: that the model matches the engine, and that the writer computes the lowered plan, rest on tests (`docs/trusted-base.md`).


------------------------------------------------------------------------


#### PROVED_WITH_CHECKS


Every run that finishes satisfies the postconditions. A run stops where


`PROVED_WITH_CHECKS=``"proved_with_checks"`


a check of `Report.assumed` fails on the data.


------------------------------------------------------------------------


#### UNPROVED


A postcondition is not proved, a run-time error is possible, a


`UNPROVED=``"unproved"`


precondition is needed, Substrait allows more, or no engine's doubles meet the observation.
