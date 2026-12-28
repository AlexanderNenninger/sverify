### A Substrait plan's unread fields are refused

`Report.from_substrait` and `substrait-check` refuse a plan with a field that the checker doesn't
read. Before, it ignored the field, so a query could be reported proved as if the field weren't
there. A window frame whose bound had an `offset_expr`, for example, was read as if the offset were
0. Now refused are:

- any unknown field of a relation, a window function, a frame bound, an aggregate function or a sort
  field, `offset_expr` and `comparison_function_reference` among them;
- an aggregation phase other than `INITIAL_TO_RESULT`;
- an option of a window function that the checker doesn't know;
- an `enhancement` in an `advanced_extension`.

Fields that change no result, such as `hint` and `optimization`, are still accepted. No plan that
sverify writes has a refused field
([#6406](https://github.com/AlexanderNenninger/sverify/issues/6406)).
