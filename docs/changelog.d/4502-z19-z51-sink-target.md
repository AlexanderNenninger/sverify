### `check --against-sink` and JUnit report a weakened sink contract

- `sverify check file.py:<transform> --against-sink` compared no stored node when the
  target named the transform and not the node's variable, and exited 0 on a sink whose
  committed contract the code no longer proves. A transform target now selects the nodes it built.
- `--format junit` showed such a node as a passing case with `failures="0"`, though the
  exit code was 1. The drift is now the failure of the node's case
  ([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).
