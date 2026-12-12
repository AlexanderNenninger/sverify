### Refresh: retries, held batches and content digests

- A refresh whose replan fails after a schema change takes back the rows its inputs took, so a retry applies the batch once ([#3749](https://github.com/AlexanderNenninger/sverify/issues/3749)).
- `on_violation="hold"` over a static source written to a sink holds the node and commits nothing, without a digest conflict ([#3755](https://github.com/AlexanderNenninger/sverify/issues/3755)).
- A static source's content digest hashes every column whatever their names; a sink recorded before this reads as other contents once, and the node is computed again ([#3753](https://github.com/AlexanderNenninger/sverify/issues/3753)).
