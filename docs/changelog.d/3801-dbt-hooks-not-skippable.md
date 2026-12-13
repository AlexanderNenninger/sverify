### sverify-dbt skips no test in a project with pre-hooks or post-hooks

`sverify-dbt check --selectors` listed a test as skippable though a pre-hook could change the model's input after the input's tests ran. dbt runs a node's hooks right before and after it, and a hook may write to any relation ([#3801](https://github.com/AlexanderNenninger/sverify/issues/3801)).

In a project where any node has a pre-hook or post-hook, every proved test of the project is now listed as proved of its SELECT, and `dbt build` keeps running them. The report lists each hook with its node, and `--json` gives them under `hooks`. An `on-run-start` or `on-run-end` hook doesn't count.
