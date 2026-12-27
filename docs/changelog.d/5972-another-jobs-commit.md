### Two jobs on one sink no longer leave a row in it twice

If something outside sverify changed a sink and one job replaced its table, a second running job at the same source versions could take that commit for its own. Where the two jobs' double sums differed in the last digits, the second job's next change left the old row beside the new one, with no error ([#5972](https://github.com/AlexanderNenninger/sverify/issues/5972)). Each commit of a `DeltaSink` or an `IcebergSink` now carries a random id beside sverify's record, `sverify.commit_id`, and a job checks it before it writes a change onto the stored rows. After a write that landed but raised an error, the job also recognises its own commit and goes on from it.

Commits of 0.12 and earlier have no id. Two jobs on one sink are covered once both run this release.
