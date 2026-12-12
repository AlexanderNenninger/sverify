### The CLI's error codes are the exceptions' codes

The `code` of an error in `sverify check --json` and the other commands' JSON is now the exception's own `code` from `sverify.errors` ([#3620](https://github.com/AlexanderNenninger/sverify/issues/3620)). `memory` becomes `memory_limit`. A failed precondition prints `precondition_failed` instead of `not_proved`, and a refused route prints `route_refused` instead of `error`. `sverify explain` explains every code the CLI prints. Exit codes are unchanged.
