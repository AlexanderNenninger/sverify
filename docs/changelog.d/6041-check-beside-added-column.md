### Polars: a restarted job checks new rows beside an added column

If somebody added a column to a source and a job on Polars restarted, two checks stopped with
`Unsupported: table t has 1 columns, the plan 2`: that of a new row which breaks a precondition, so the row was never
named, and that of a sum's assumed bound, which stopped the job on good rows too. No wrong row was written. A check now
leaves out an added column that it doesn't read ([#6041](https://github.com/AlexanderNenninger/sverify/issues/6041)).
