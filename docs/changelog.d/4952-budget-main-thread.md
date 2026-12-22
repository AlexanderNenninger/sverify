### `sverify.cli.budget` refuses a finite budget off the main thread

`budget` is the watchdog of a command-line entry point: it takes the process's alarm and ends the process when a block does not stop. Off the main thread it ran the block with no deadline and said nothing; it now raises `RuntimeError` for a finite budget, and a budget of 0 still runs anywhere. The docs say it is not for a library that embeds sverify ([#4952](https://github.com/AlexanderNenninger/sverify/issues/4952)).
