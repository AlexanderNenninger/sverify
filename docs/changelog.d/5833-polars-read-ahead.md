### A Polars read-ahead limit set during a refresh is kept

If your program sets `POLARS_ROW_GROUP_PREFETCH_SIZE` while a refresh runs on Polars, the store's next query no longer replaces your value with its own ([#5833](https://github.com/AlexanderNenninger/sverify/issues/5833)). No result changed.
