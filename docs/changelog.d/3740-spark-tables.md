### Spark's profile matches what Spark computes

- Spark's `round` may round half to even (`bround`)
  ([#3738](https://github.com/AlexanderNenninger/sverify/issues/3738)).
- Integer `power` and `log(b, x)` outside its domain are shimmed
  observations, a logarithm of zero is `NULL` (a new `on_log_zero` value),
  shift counts outside 0 to 63 raise as the reference does, and `x % 0.0` on
  a double is no longer modelled as a value Spark returns
  ([#3740](https://github.com/AlexanderNenninger/sverify/issues/3740)).
- The cast of a double to a decimal claims no bound against the reference
  ([#3743](https://github.com/AlexanderNenninger/sverify/issues/3743)).
