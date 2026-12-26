### A rewrite that reads a table with another schema isn't confirmed

`sverify.proposers.confirm` and `propose_rewrite` could answer `confirmed` for a proposed plan
that reads a table with other columns or column types than the report's query. The checker
compared the plans by the tables' names. It now refuses such a plan and names the table
([#5997](https://github.com/AlexanderNenninger/sverify/issues/5997)).
