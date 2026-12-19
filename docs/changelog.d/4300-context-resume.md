### A restarted job binds the context again

A node whose view reads the context (`ibis.now()`, `ibis.today()`,
`CURRENT_TIMESTAMP`) no longer resumes the rows a previous run stored. A
restart with unchanged sources computed nothing new, so the sink got the
previous run's timestamp again. The view is now computed under the restart's
own binding, and the refresh says why
([#4300](https://github.com/AlexanderNenninger/sverify/issues/4300)).
