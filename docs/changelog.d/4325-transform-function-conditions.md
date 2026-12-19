### A transform proves a function condition again when its state changes

A transform caches its proof per input schema and condition. A condition
given as a function was cached by the function alone, so after the state
it captured changed, a call reused the proof made under the old state and
checked the data under the new one. The cache now holds the condition the
function states over the input's schema, so a changed one is proved again
([#4325](https://github.com/AlexanderNenninger/sverify/issues/4325)).
