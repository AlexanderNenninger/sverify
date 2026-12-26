### A node with a list or struct column in an Iceberg sink takes deletes

Deleting or updating a row of such a node stopped the refresh with `ArrowNotImplementedError`, and every later refresh stopped too. Now the refresh replaces the table's rows instead. New rows alone are still appended ([#5734](https://github.com/AlexanderNenninger/sverify/issues/5734)).
