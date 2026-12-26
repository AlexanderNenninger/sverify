### A misspelt guard-free theorem is refused

- An engine whose record names another guard-free theorem than its manifest states (`Profile.guard_free_theorem`, `theorems.guardFree`) is refused at its first use, with both names. Before, a wrong name would have failed only the first run without its guards ([#5011](https://github.com/AlexanderNenninger/sverify/issues/5011)).
