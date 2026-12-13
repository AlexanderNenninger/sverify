## cli.main()


Run the [sverify](io.Stored.md#sverify.io.Stored.sverify) command with `argv` (default: `sys.argv[1:]`) and


Usage

``` python
cli.main(argv=None)
```


return its exit code: 0 proved (a refresh committed every row), 1 not proved, 2 usage error, 3 unsupported, 4 time or memory budget exceeded, 5 a refresh quarantined rows, 6 error, 7 refused (no route to the engine), 8 a refresh held a node (a condition failed or a run-time check fired).
