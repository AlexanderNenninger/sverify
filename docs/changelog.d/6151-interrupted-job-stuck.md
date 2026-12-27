### An interrupted refresh no longer leaves a running job stuck

After Ctrl-C in a refresh, or another interrupt, every later refresh of that job could fail until the job was built again: with `KeyError` for one of its tables, or on DuckDB with `ResourceInUseException: connection has an unfinished result from execute()`. The stored tables kept their rows. Now the job keeps each table it holds in memory, and the next refresh goes on ([#6151](https://github.com/AlexanderNenninger/sverify/issues/6151)).
