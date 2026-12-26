### Arrow Flight is removed

`sverify.io.flight` with `FlightSource`, the test server `sverify.testing.FlightLog` and the
`flight` extra are gone. `FlightSource` read only from servers that follow sverify's own log
convention, so an ordinary Flight server could not be read with it
([#6062](https://github.com/AlexanderNenninger/sverify/issues/6062)). A refresh that meets a
table `FlightSource` wrote stops with a message that says what to do. The removal also settles
[#5936](https://github.com/AlexanderNenninger/sverify/issues/5936),
[#5937](https://github.com/AlexanderNenninger/sverify/issues/5937),
[#5938](https://github.com/AlexanderNenninger/sverify/issues/5938) and
[#5755](https://github.com/AlexanderNenninger/sverify/issues/5755).
