### An inferred precondition survives `copy` and `pickle`

An issue or a report that held an inferred precondition (the bound a hint proposes) could not be copied or unpickled: `copy.copy`, `copy.deepcopy` and `pickle.loads` raised `TypeError: Inferred.__new__() missing 1 required positional argument: 'text'`. They now give an equal condition with the same text, column and fact, so a report can be read in a worker process and passed back
([#5620](https://github.com/AlexanderNenninger/sverify/issues/5620)).
