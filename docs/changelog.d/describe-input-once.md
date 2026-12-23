### Checking a plan over a wide table takes less time

The checker's error bounds described the input of a projection again for each of its columns, and
the input of an aggregate again for each of its measures, so `describe()` over a table of 100
columns took more than a minute in 0.12.0. Each node's input is now described once. No verdict,
bound or route changes.
