### A stored row that breaks a new guarantee

If a restarted node had a guarantee that its sink's record lacked, and a stored row broke it, every refresh stopped with
`ResumeRefused`. That also hit a node whose source had been corrected since: a stricter precondition on one node stopped
the next one for good ([#6763](https://github.com/AlexanderNenninger/sverify/issues/6763)). Such a node is now computed
again, and its report says why. Where the sink may have the only copy of a row, for example in final time buckets, it
still stops, and the message says where the guarantee comes from. No wrong rows were stored.
