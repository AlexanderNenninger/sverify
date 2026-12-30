### A stricter precondition after the source was corrected

If a node got a stricter precondition after its source was corrected, the node went on, but the next node stopped at
every refresh with `ResumeRefused`: its stored rows were those of before the correction
([#6763](https://github.com/AlexanderNenninger/sverify/issues/6763)). It is now computed again. A sink that may have the
only copy of such rows, for example in final time buckets, still stops it. No wrong rows were stored.
