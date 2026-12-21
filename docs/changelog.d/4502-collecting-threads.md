### A check refuses only its own file's refresh

A `sverify.cli.discover` in one thread no longer refuses a `refresh` in a thread that was already
running. The refusal covers the checked file's own thread and the threads started
while it is checked (#4502).
