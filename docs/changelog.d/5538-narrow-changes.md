### Only the stored tables that a fix can have touched are computed again

A fix of a wrong result used to have every stored node computed again at the next
refresh. A fix can now name the plans that it can move: those nodes are computed
again, and every other one resumes. The first such fix is the cast of a FLOAT
column to DOUBLE ([#5538](https://github.com/AlexanderNenninger/sverify/issues/5538)).
[Upgrading](upgrading.md) says which queries are touched and which nodes stop.
