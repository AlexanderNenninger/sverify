### Two fixes for Iceberg tables

- A data file that was removed from a table and added again lost the rows that a position delete file from before its return had taken out ([#5735](https://github.com/AlexanderNenninger/sverify/issues/5735)). As the Iceberg specification says, such a delete no longer applies to the file.
- After another tool compacted a quarantine table, a restarted job gave the rows in it a new time and source version ([#5781](https://github.com/AlexanderNenninger/sverify/issues/5781)). It now keeps those of the first time each row was set aside.
