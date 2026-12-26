### Quarantine and final time buckets

Up to 0.12, a sink's record counted a row as expired if quarantine set it aside after its time
bucket was final ([#5890](https://github.com/AlexanderNenninger/sverify/issues/5890)). The count
stays in the record. So after a change of the node's plan, the first refresh can stop with a
`ValueError` ("the sources expired … of their rows") although the source still has every row. No
stored row is wrong. If you know that the source is complete, write the node to a new sink, and
keep the old table until you've compared them.
