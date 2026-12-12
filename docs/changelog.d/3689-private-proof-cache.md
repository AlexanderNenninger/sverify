### The proof cache trusts only the user's own files

The proof cache's directories are created readable and writable by the user
alone, and a cache directory the user owns loses the write permission of
others. A cache directory another user owns is skipped with a warning, and an
entry another user owns or others may write is a miss, since whoever writes
the cache decides the verdicts. An entry copied to another request's name is a miss
([#3689](https://github.com/AlexanderNenninger/sverify/issues/3689),
[how-to-command-line.md](how-to-command-line.md)).
