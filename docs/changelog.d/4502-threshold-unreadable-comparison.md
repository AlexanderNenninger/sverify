### `threshold` refuses a comparison it cannot read, whatever the measure

`threshold(..., fails=["< 1.2.3"], none_failing=None, empty=None)` was accepted:
a NULL measure meets no comparison, so the number was never read. The numbers
of every comparison are now read first, and a malformed one raises
`ValueError: threshold: '1.2.3' is not a number`
([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).
