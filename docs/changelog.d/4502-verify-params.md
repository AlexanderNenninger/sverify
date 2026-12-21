### Messages and reports about `verify(params=)`

- The report lists only the parameter values that the query or a parameter's
  condition reads, not every value passed in `params`.
- The errors about a parameter in a postcondition or a table's condition no
  longer suggest binding it with `params=` alone, which binds the query only.
  Write the value in the condition
  ([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).
