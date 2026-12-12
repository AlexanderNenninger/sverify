### The proof cache trusts only the user's own files

The proof cache's directories are created readable and writable by the user
alone. A cache directory or entry that another user owns, or that others may
write, is skipped with a warning, since whoever writes the cache decides the
verdicts. An entry copied to another request's name is a miss
([#3689](https://github.com/AlexanderNenninger/sverify/issues/3689),
[how-to-command-line.md](how-to-command-line.md)).
