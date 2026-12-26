### The command line shows every failure in its CI formats

- `sverify check --format junit` fails a case whose postcondition depends on what its lenses ignore, and SARIF gives it the level `error`. The exit code said not proved while JUnit said `failures="0"` ([#6004](https://github.com/AlexanderNenninger/sverify/issues/6004)).
- A dbt project that fails without output (one that is not compiled) is one more error finding in SARIF, JUnit and the GitHub format. It was missing from the merged log or suite ([#6005](https://github.com/AlexanderNenninger/sverify/issues/6005)).
- `sverify check --fix` leaves a function of the same name alone when the transform it fixes is defined in another file ([#6002](https://github.com/AlexanderNenninger/sverify/issues/6002)).
- The OpenLineage reader refuses a `sverify_contract` facet of a newer format, with the error that says to upgrade sverify ([#6008](https://github.com/AlexanderNenninger/sverify/issues/6008)).
