### Incremental store: four fixes from the store review

- A source whose old files were vacuumed and whose new snapshot is empty now
  empties the views reading it; they kept the deleted rows before
  ([#4294](https://github.com/AlexanderNenninger/sverify/issues/4294)).
- A sink that must be rewritten after a view retired time buckets, for
  example after another writer changed it, keeps the retired buckets and
  rewrites only the open ones. A view that reads the context (`ibis.now()`,
  `ibis.today()`) retires no buckets, as its sink is rewritten on every run
  ([#4302](https://github.com/AlexanderNenninger/sverify/issues/4302)).
- A source with an `on_violation` policy keeps every column in the store, so
  a row delivered again is still identical to the row held, even when no
  view reads some of its columns
  ([#4297](https://github.com/AlexanderNenninger/sverify/issues/4297)).
- A view with exact sums or averages of doubles finishes them from its exact
  state when it is recomputed from a snapshot and when `audit=True` checks
  it, as maintenance does; the audit no longer rejects a correct view
  ([#4295](https://github.com/AlexanderNenninger/sverify/issues/4295)).
