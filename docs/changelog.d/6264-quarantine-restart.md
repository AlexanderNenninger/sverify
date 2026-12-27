### A restart keeps the quarantined rows that the source no longer returns

If a `from_query` source was purged, or files of a `from_files` folder were removed, the quarantine table could have the only copy of the rows that a node with `on_violation="quarantine"` had set aside. A restarted job then replaced the table with the rows that the source still returned, without a message. Releases up to 0.12.1 do this. The rows now stay, as in a job that runs on, until you delete them from the quarantine table ([#6264](https://github.com/AlexanderNenninger/sverify/issues/6264)).

If you change the rules, a row that the source no longer returns is judged by the new ones too. One that passes goes to the node. One that breaks a rule that now raises or holds the batch does that, until you delete it from the quarantine table.

A node whose quarantine rules were all removed used to leave its old rows in the quarantine table. They now go to the node, and the table is emptied ([#5940](https://github.com/AlexanderNenninger/sverify/issues/5940)).
