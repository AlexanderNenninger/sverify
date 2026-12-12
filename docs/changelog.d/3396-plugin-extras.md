### A plugin's function list speaks only for its own engine

An installed plugin's list of functions grants them to its own engine and no longer takes a function from another engine. The standard functions (the model's and Substrait's extensions', less the black boxes) run on every engine that does not refuse them, the engine extras only on an engine that lists them, and any other name only on an engine that lists it ([#3653](https://github.com/AlexanderNenninger/sverify/issues/3653)).
