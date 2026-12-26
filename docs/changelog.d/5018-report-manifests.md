### A report names the manifests its engines were loaded from

- Where sverify's checker loaded an engine from its manifest, a report's JSON says which one: `checker.manifests` holds each such engine's package and the seal the checker computed ([#5018](https://github.com/AlexanderNenninger/sverify/issues/5018)). `Report.details()` prints a line for each. A report without such engines is as before.
