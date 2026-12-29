### Threads that refresh the same node take turns in order

Where several threads refresh a node, they now get their turns in the order they came.
A thread that also waits for another node lets the others by meanwhile. Before, a thread that refreshed again and again could keep the others waiting for as long
as it went on ([#6479](https://github.com/AlexanderNenninger/sverify/issues/6479)).
