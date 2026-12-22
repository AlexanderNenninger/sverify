### A route's class leaves out what the plan can't reach

An engine's route class no longer counts a dependency that the plan provably
never reaches, such as the NaN order of a `MIN` or `MAX` over values that hold
no double, unless the engine's writer still writes a shim for it. Seven
catalogue plans move from `shim` to `exact` on Polars. Each verdict lists these
dependencies under `unreached`, with the reason each one left the class or
why it stays, and names the theorem that covers them
([#4930](https://github.com/AlexanderNenninger/sverify/issues/4930)).
