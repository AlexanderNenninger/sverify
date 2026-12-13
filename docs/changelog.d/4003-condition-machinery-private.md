### Table conditions keep their machinery private

The members that check and plan a table condition (`unique`, `references`,
`arrives_within`, `max_rows`, `rows_per`, `non_overlapping`) now start with
an underscore: `entry`, `on_state`, `batched`, `label`, `count_query`,
`settle`, `violating`, `plan_entry`, `per_key`, `capped_by`, `ensured` and
`check_batch`. They were never documented, and with the underscore they are
outside the 1.x promise
([#4003](https://github.com/AlexanderNenninger/sverify/issues/4003)). A
condition's text is the new `sv.label(cond)`, also the key of
`ConditionError.errors`, and a checked one's is `CheckedCondition.label`.
