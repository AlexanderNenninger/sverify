With exit code 0, the `status` in the JSON of `sverify refresh` and `sverify check` is no longer always `proved`. It is `checked` where a postcondition is only checked on the data (`on_unproved="check"`), and `unverified` where a refresh ran a node whose contract isn't proved (`on_unproved="warn"`). A job that compares it with `"proved"` now fails for such nodes. To accept them as before, test the exit code, which stays 0:

```bash
sverify refresh pipeline.py:daily --format json > refresh.json || exit 1
```
