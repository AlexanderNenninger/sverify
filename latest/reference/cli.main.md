## cli.main()


Run the [sverify](io.Stored.md#sverify.io.Stored.sverify) command with `argv` (default: `sys.argv[1:]`) and


Usage

``` python
cli.main(argv=None)
```


return its exit code ([ExitCode](cli.ExitCode.md#sverify.cli.ExitCode)): 0 proved, or unproved postconditions checked on the data without `--require-proved` (a refresh committed every row), 1 not proved, 2 usage error, 3 unsupported, 4 refused (no route to the engine), 5 time or memory budget exceeded, 6 a refresh quarantined rows, 7 a refresh held a node (a condition failed or a run-time check fired), 8 error.
