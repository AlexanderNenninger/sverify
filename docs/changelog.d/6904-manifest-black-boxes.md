### The checker reads an engine's own functions from its manifest

A package that ships a manifest can state the functions that only its engine has, under `black_boxes`: each
one's types, whether it may raise, its laws and the facts that show them. The checker then judges a plan that
calls one. It computes no value, and its verdict holds for every function that fits the row. A row that it can't use is refused
with the function and the key named, and so is a plan that calls the function under another engine's semantics.
The SQL lift and `verify` don't read these functions yet
([#6904](https://github.com/AlexanderNenninger/sverify/issues/6904)).
