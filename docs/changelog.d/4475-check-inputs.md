### `Report.check_inputs` checks every input it needs

`Report.check_inputs` now checks more of the inputs its preconditions need
([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475)):

- It checks `non_overlapping` on the data, where it used to fail on every
  table. The count of violating rows includes each row of an overlapping
  pair, and each row whose bounds are out of order.
- The rows of a repeated NULL key appear in the uniqueness error.
- `references` between columns of two kinds of value, such as a decimal and a
  double, is refused when verifying, because the model's reference is value
  equality.
