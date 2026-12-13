### Exact double sums from the first refresh

- A maintained view's `SUM` and `AVG` of doubles are exact from its first
  refresh. The first refresh summed in the engine's order before, so values
  that cancel, such as `1e16` and `-1e16`, could give a different value until
  a change touched the group, and a new job could disagree with a resumed one
  ([#3920](https://github.com/AlexanderNenninger/sverify/issues/3920)).
