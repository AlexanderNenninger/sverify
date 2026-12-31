### A refused engine manifest stops its own engine only

A package's engine manifest that sverify refuses, such as a file changed after it was sealed, stopped every `verify` that
names no engine. Now only a use of that engine stops, and the message names its package
([#6843](https://github.com/AlexanderNenninger/sverify/issues/6843)).
