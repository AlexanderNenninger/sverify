### Fixed: a SQL step that writes a column with its schema runs through Ibis

A SQL step that writes a column so, such as `main.orders.k`, runs through Ibis now. It had failed with `Referenced table "main.orders" not found` ([#7020](https://github.com/AlexanderNenninger/sverify/issues/7020)).
