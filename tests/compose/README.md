# Composed requests

These are `--contract` requests, recorded from the request `sverify.verify`
builds (`contract_request` in `python/src/sverify/_verdict.py`):

- `producer.json` filters `t` to `a >= 0`, proves that postcondition, and proves
  `k` a key.
- `consumer.json` reads that output as its table `x` and assumes the same
  condition and key.
- `consumer_reordered.json` is the same consumer with `x`'s columns in the other
  order.

`#guard`s in `SubstraitLean/Compose.lean` check that `linkB` links the producer to
`consumer.json` and refuses `consumer_reordered.json`. They run when the module
builds (`lake build SubstraitLean.Compose`). The link takes no column map yet, so
each precondition has to be the same parsed expression as a proved
postcondition (#4641).
