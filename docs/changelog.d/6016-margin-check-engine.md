### A run checks its output on the session you give it

- The postconditions that `on_unproved="check"` leaves to the output are now checked on
  the session given to `run`, and no longer on sverify's own
  ([#6017](https://github.com/AlexanderNenninger/sverify/issues/6017)).
- A session object that counts as false is used, and no longer replaced with the
  connection's engine.
