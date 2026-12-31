### A held batch no longer writes the sink, or stops a job after the source is corrected

- With `on_violation="hold"`, a held refresh of a node that reads the clock, such as `ibis.now()`, wrote its sink
  again although the report said that nothing was committed
  ([#5926](https://github.com/AlexanderNenninger/sverify/issues/5926)). It wrote the rows of the versions the node
  is held at, so no row of the held batch reached the sink. Now it writes nothing.
- A job restarted with a new condition under `"hold"` was held by rows of the version that its sink had recorded,
  also after the source had corrected them, and never went on
  ([#5963](https://github.com/AlexanderNenninger/sverify/issues/5963)). It now goes by the rows that the source has,
  as with `"error"` and `"quarantine"`, and computes the node again once.
