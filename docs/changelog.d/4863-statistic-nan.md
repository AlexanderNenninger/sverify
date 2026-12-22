### A statistical aggregate that is NaN though no input is NaN raises

VAR, STDDEV, COVAR and CORR in written SQL raise where the engine's value is
NaN though no input is NaN, as a double SUM does. The portable semantics gives
no NaN there, and an engine's algorithm can overflow or underflow on the way
([#4863](https://github.com/AlexanderNenninger/sverify/issues/4863)).
