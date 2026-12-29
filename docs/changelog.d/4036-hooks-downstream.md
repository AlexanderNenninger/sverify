### A hook or a Python model takes fewer skips away

sverify-dbt skipped no test of a project with a pre-hook, a post-hook or a Python model. Now a proved test stays skippable where each of them is on a model that reads the test's model, directly or through other models, since dbt runs those after the test ([#4036](https://github.com/AlexanderNenninger/sverify/issues/4036)). A hook on every model still leaves no skip.
