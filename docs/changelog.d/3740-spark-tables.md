### Spark's profile matches what Spark computes

- Spark's `round` may round half to even (`bround`)
  ([#3738](https://github.com/AlexanderNenninger/sverify/issues/3738)).
- Integer `power`, `log(b, x)` outside its domain and shift counts outside 0
  to 63 are shimmed observations, and `x % 0.0` on a double is no longer
  modelled as a value Spark returns
  ([#3740](https://github.com/AlexanderNenninger/sverify/issues/3740)).
