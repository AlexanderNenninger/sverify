- The checker reads four more shapes of Substrait plan correctly
  ([#4441](https://github.com/AlexanderNenninger/sverify/issues/4441)):
  - `IN` over decimals of different scales compares their values, where it gave
    NULL; `IN` of a decimal and a double is refused, as `=` is;
  - a black-box function checks the types of its constant arguments as it checks
    a column's: `list_sum([1.5, 2.5])` is refused, where it gave NULL;
  - a constant `arrow_cast`, which ignored the width of its target type, is
    refused, as it was over a column;
  - a window aggregate with `IGNORE NULLS` over a computed argument keeps it in
    the written plan.
