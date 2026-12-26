`FlightSource`, `sverify.io.flight`, `sverify.testing.FlightLog` and the `flight` extra
(`pip install 'sverify[flight]'`) are removed.

To go on reading a Flight server, use one of these:

- A subclass of `sverify.io.Source` that reads the server in its own `read(since)`
  ([Writing your own sources and sinks](how-to-custom-io.md)).
- 0.12's `sverify/io/flight.py`, copied into your project. It needs `pyarrow` built with Flight,
  as the PyPI wheels are, and its source keeps its cursors, so a sink it wrote goes on. It uses private names of sverify, so a later release may break the copy.

A node whose sink holds a table `FlightSource` wrote stops at its next refresh with a
`ValueError`, and writes nothing. A source of your own can't resume from the batch numbers in
that table's cursor: write the node to a new sink, and keep the old table as the record.
`pip` warns that sverify has no `flight` extra: drop it from your requirements.
