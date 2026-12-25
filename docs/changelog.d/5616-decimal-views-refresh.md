### Stored views beside decimal arithmetic refresh

A stored view with a window or a distinct count over decimal arithmetic, such as
`(t.price * t.rate).nunique()` by a key, failed at its first refresh: the join on the changed
keys could not be written ([#2508](https://github.com/AlexanderNenninger/sverify/issues/2508)).
It is kept by touched groups now. A view whose touched groups cannot be planned is recomputed
and diffed, and its status says why.
