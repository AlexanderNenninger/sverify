### sverify-dbt: a test beside a `SUM` that doesn't read it is skipped again

Where a proof assumes that a `SUM` of integers or decimals fits its type, every test on the model's rows ran in `dbt build`, even one that doesn't read the sum. Now such a test stays skippable unless a filter, a join, a group key or a `DISTINCT` reads the sum, as it already did beside a double that may overflow. The key of a grouped sum is an example. `Postcondition.without_assumed` holds for these conditions too ([#6353](https://github.com/AlexanderNenninger/sverify/issues/6353)).

On the [measured projects](dbt-measurements.md) none of the 177 skipped tests runs again because of an assumption. It was 6 before.
