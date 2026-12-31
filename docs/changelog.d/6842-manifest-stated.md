### An engine manifest's version range and refused functions count

A package's engine manifest can state which versions of the engine it holds for, and which functions the engine doesn't
run. sverify read neither: a version outside the range ran with a warning, one inside it could be refused, and a plan with
a refused function kept its route. Both now count, and a refused function that sverify has no name for is an error
([#6842](https://github.com/AlexanderNenninger/sverify/issues/6842)).
