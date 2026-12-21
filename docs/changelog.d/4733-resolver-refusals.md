### The secrets resolver refuses settings it used to ignore

The resolver raises an error for three settings that used to be accepted
without taking effect: options for the `env` and `file` backends, a Bao
`kv_version` other than 1 or 2, and a credential scope (`reads`, `writes`, or
`Storage(reads=, writes=)`) given as one string rather than a list of
prefixes ([#4733](https://github.com/AlexanderNenninger/sverify/issues/4733)).
