### A fused step's warning on its bound shows only for doubles

A refresh warned that a fused step "is within its own plan's bound" also where the step's result could differ only in
the order of its rows or in a zero's sign. It now warns only where a double of the step may differ
([#6432](https://github.com/AlexanderNenninger/sverify/pull/6432)).
