### Two ways a sink could stay wrong

- Two jobs wrote one sink, and a source table was deleted and created again at the same version. The first job then wrote its next change onto the other job's rows, so a row could be stored twice ([#5731](https://github.com/AlexanderNenninger/sverify/issues/5731)). It now replaces the rows.
- A `sink_from` callback stored its rows and then raised, and the source went back to the rows of the refresh before. The callback wasn't called again, so what it had stored stayed ([#5761](https://github.com/AlexanderNenninger/sverify/issues/5761)). It now gets the rows after each failed call.
