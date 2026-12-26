### A `DeltaSink` no longer drops another writer's CHECK whose name starts with `sverify_`

A sink that replaces a table's rows dropped every CHECK constraint named `sverify_…`, also one that another application had added. Now it drops only the constraints its last contract records, by name and condition. The refresh stops with a `ValueError` where the node doesn't guarantee one of the others, as it did for any other name ([#5769](https://github.com/AlexanderNenninger/sverify/issues/5769)).
