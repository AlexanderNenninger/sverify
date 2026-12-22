- The checker refuses five kinds of malformed Substrait plan it used to misread
  ([#4441](https://github.com/AlexanderNenninger/sverify/issues/4441)):
  - an aggregate measure sorted by a column its input lacks;
  - a virtual-table decimal wider than its column's precision;
  - a filter or join condition that is not a boolean;
  - a `LAG` or `LEAD` whose default isn't of its column's type, or with more
    than three arguments;
  - `LAG`, `LEAD`, `FIRST_VALUE`, `LAST_VALUE` or `NTH_VALUE` with
    `IGNORE NULLS`.

  Plans from Ibis and the SQL lift don't take these forms.
