### A transform refuses dates outside the years 1 to 9999 on your own connection

A transform called on a table of your own Ibis connection now raises an error where a column that it uses holds a date or timestamp outside the years 1 to 9999, `infinity` among them, or an integer of more than 38 digits ([#6890](https://github.com/AlexanderNenninger/sverify/issues/6890)). `sv.connect()` refuses such a table already. Filter these rows first, or cast the column to text. Each call runs one more query on each table with such columns, and one for each list of them.
