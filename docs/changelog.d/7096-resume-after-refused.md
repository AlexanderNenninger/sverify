### A node resumes after a refused batch whose rows were taken out again

A group refused a batch, a corrected one took its rows out of the source again, and a node that hadn't resumed since the job started couldn't go on from its sink: `cannot delete … no such row`. It was computed again in full, or stopped with `SinkKept` where its sink held a row that the source has dropped. `Source.snapshot(version)` now adds up the batches it undoes, so the node resumes ([#7096](https://github.com/AlexanderNenninger/sverify/issues/7096)).
