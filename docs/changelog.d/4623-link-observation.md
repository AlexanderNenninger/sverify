### A link is proved under the producer's observation

When a contracted transform reads another's output, its requirements on that input are now proved under the producer's observation (`sv.equivalent(...)`), no longer under the default one. A producer that guarantees its doubles only within a tolerance doesn't make `a <= 0.1` hold exactly downstream. That requirement is now unproved at the link, and checked on the data under `on_unproved="check"` (#4623).
