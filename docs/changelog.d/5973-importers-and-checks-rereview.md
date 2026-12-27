### ODCS and OpenLineage read less than they guessed, and `assert_contract` checks what was proved

- ODCS import keeps `unique` on a column that belongs to a composite primary key. It dropped it, so a contract that says a column is unique alone was read as only the key of the pair ([#5973](https://github.com/AlexanderNenninger/sverify/issues/5973)).
- A `rowCount` rule with two comparisons, such as `mustBeGreaterThan` beside `mustBeLessOrEqualTo`, is reported as unread, and an error under `strict=True`. It was read as `max_rows` alone, which lost the lower bound ([#5974](https://github.com/AlexanderNenninger/sverify/issues/5974)).
- Verifying an OpenLineage query whose inputs have one name in two namespaces raises `UnsupportedError` naming both. The second schema replaced the first, and the order of the inputs picked the proof ([#5975](https://github.com/AlexanderNenninger/sverify/issues/5975)).
- `assert_contract` checks the postconditions as the proof froze them, in place of calling the transform's own callables again, which can read a variable that has changed since ([#5978](https://github.com/AlexanderNenninger/sverify/issues/5978)).
- The documentation of `sv.sql` and `Node.pipe` says `TypeError` for a binding failure, which is what they raise, and names `name=` where it said `as_` ([#5980](https://github.com/AlexanderNenninger/sverify/issues/5980)).
