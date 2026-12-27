### Sources stop changing rows without a word when files, floats or a failed read differ

- A `from_files` source with no `schema=` refuses a file whose columns aren't those of the files read before. Read under the first file's schema, a renamed column was NULL and a new one dropped, and a restart could take its schema from a file that sorts first ([#5746](https://github.com/AlexanderNenninger/sverify/issues/5746)). Give `schema=` to read files that differ.
- A batch whose double doesn't round-trip through the source's float column is refused, as `from_frame` already did. Arrow had rounded `1 + 2**-30` to `1` and seen no change ([#5747](https://github.com/AlexanderNenninger/sverify/issues/5747)).
- A source gets a copy of its cursor to read from, and the cursor of a batch is copied when the batch is accepted, so a reader that moves its cursor and then raises no longer moves the committed one ([#5748](https://github.com/AlexanderNenninger/sverify/issues/5748)).
