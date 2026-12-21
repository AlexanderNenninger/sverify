### `sverify check` keeps every target's failure

`sverify check` no longer loses a failure
([#4274](https://github.com/AlexanderNenninger/sverify/issues/4274)):

- A file that raises `SystemExit` while it's checked is an error of that
  target (exit 8). The other targets are still checked and reported.
- Each target imports its own neighbouring modules: two targets in two folders
  that each import a `local_contract.py` are checked against their own.
- `--fix --against-sink` compares the fixed file with its sinks, so a weakened
  contract still fails the check after a fix elsewhere in the file.
