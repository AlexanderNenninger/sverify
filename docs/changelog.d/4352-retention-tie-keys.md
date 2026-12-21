### Verification releases its inputs, and tie keys name the right columns

([#4352](https://github.com/AlexanderNenninger/sverify/issues/4352))

- Verifying an Ibis expression over an in-memory table no longer keeps the
  table alive afterwards. Five verifications of 200,000-row tables used to
  hold 16 MB.
- A decorated transform's result is released when its caller drops it.
- `report.ties` names a key on a column whose name holds a comma (`g, h`)
  instead of failing.
- `report.ties` suggests a key of only the window's order columns when they
  come through a projection. Before, it named every column of the projection,
  and the key was then not suggested at all.
