### An inferred bound stays inside the column's type

`verify` failed with a `ConditionError` on a condition it had inferred itself,
where the bound rounded to 2**63, as for
`9223372036854775807 + (9223372036854775807 - i)`. It now states the exact
bound there, `i >= 9223372036854775807`, and none where no value of the type
meets it
([#5258](https://github.com/AlexanderNenninger/sverify/issues/5258)).
