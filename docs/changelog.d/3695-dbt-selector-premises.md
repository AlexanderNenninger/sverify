### The dbt guide states when the `sverify_proved` selector holds

[How to check a dbt project](how-to-dbt.md#skip-the-proved-tests) now says what a build that excludes `sverify_proved` must do: check the compile of the same target and vars, select the upstream models and their tests (`+model`), and write the selector right before the build rather than commit it ([#3695](https://github.com/AlexanderNenninger/sverify/issues/3695)).
