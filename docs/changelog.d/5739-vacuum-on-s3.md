### A running job goes on where a source on S3 was vacuumed

A Delta or Iceberg source on S3 can be vacuumed past the version that a running job holds. Each refresh of that job then stopped with an error such as `HTTP Error: HTTP HEAD error checking 's3://…' (HTTP 404 Not Found)`, until the job was restarted ([#5739](https://github.com/AlexanderNenninger/sverify/issues/5739)). The refresh now computes the node again from the source's new version, as it does over local files. The files are looked up only after a read has failed, so other refreshes make no further requests.
