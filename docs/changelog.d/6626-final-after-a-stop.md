### A row deleted for good stays deleted when the refresh before the delete stopped

If a refresh of a node with final time buckets stopped at its write, as on a lost connection, the job and its
`DeltaSink` disagreed on which buckets were final. A row that you then deleted from the source and the sink came
back at the next refresh, without a warning, and a value that another writer had changed in a final bucket was
overwritten ([#6626](https://github.com/AlexanderNenninger/sverify/issues/6626)). A running job now goes by the
sink's last commit, as a restarted one does:

- A row that you delete from a final bucket stays deleted, and the refresh warns. An added or changed row there
  stops the refresh with `SinkKept`.
- A bucket that only the stopped refresh read far enough to close is still open. A row that leaves the source then
  leaves the sink too, also if the source's own retention removed it: a refresh that stopped doesn't end the gap
  between refreshes that the source's files must outlast.

A row that came back under an earlier release is still in the sink. Delete it again after a refresh has completed.
