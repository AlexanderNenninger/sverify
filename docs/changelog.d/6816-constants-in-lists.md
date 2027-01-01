### Fixed

- A `TIME` constant in a constant list or struct, such as `[TIME '01:02:03']`, has its value on
  Polars. It came back as a thousandth of it, in a result that sverify called proved. A stored node
  with such a constant is computed again at its next refresh on Polars (#6816).
- A constant with a time zone in a constant list or struct, such as
  `[TIMESTAMPTZ '2026-01-01 00:00:00+00']`, is refused. It came back without its time zone, while
  the report said that it had one (#6817).
