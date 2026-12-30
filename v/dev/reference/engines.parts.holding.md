## engines.parts.holding()


A function that runs with a lock held.


Usage

``` python
engines.parts.holding(lock)
```


Use it for every lock that the main thread may take, in place of `with lock`: on Python 3.14, a Ctrl-C that arrives as `with` takes the lock can leave it held.

`lock` is a function. It gets the arguments of the call and returns the lock.

Don't put it on a generator function: the lock would be free again before the first value is computed.
