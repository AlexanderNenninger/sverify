### sverify-dbt keeps the tests of a source's readers in the build where the project builds the source's table

A source may be declared over a table that a seed, a model or a snapshot of the same project writes. dbt's graph has no edge between the two, so `dbt build` can test the source on the old table, build the new one and then run the models that read it. `sverify_proved` could then hold a test that fails, after new rows or another column type. 0.12.2 and 0.13.0 have this bug too. Now every test of such a model, and of the models after it, runs in `dbt build`. The report lists the proved ones with a note that names the source and what writes its table ([#6511](https://github.com/AlexanderNenninger/sverify/issues/6511)).

To bring the skips back, read the table with `ref()` instead of `source()`.
