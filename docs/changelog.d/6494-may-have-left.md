### The refusal of a late row says when a restart helps

With two jobs on one sink, or nodes of one job refreshed apart, a node can go on from
its record while its source drops old rows. Such rows then look late, and the refresh stops
with `PreconditionError`. The message now says so, and that a restarted job reads the source
again ([#6494](https://github.com/AlexanderNenninger/sverify/issues/6494)).
