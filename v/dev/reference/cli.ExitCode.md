## cli.ExitCode


The exit code of `sverify check`, [refresh](Node.refresh.md#sverify.Node.refresh) and `explain`, and the


Usage

``` python
cli.ExitCode
```


`exit` of their JSON, from the best to the worst: the worst of several runs is their `max` (#2458).


## Attributes


`PROVED`  
0, every node proved, or its unproved postconditions checked on the data (`on_unproved="check"`, unless `--require-proved`); a refresh committed every row; `explain` explained the code; a dbt project passed `--fail-on`. The JSON's [status](Node.status.md#sverify.Node.status) says what was proved.

`NOT_PROVED`  
1, a node is not proved.

`USAGE`  
2, a flag, a missing file or a node the file lacks.

`UNSUPPORTED`  
3, a construct outside sverify's model.

`REFUSED`  
4, no route takes the proved node to the engine.

`BUDGET`  
5, the time or memory budget was exceeded.

`QUARANTINED`  
6, a refresh committed with rows quarantined.

`HELD`  
7, a refresh held a node.

`ERROR`  
8, the file raised outside a run-time check, I/O or a crash.


## Attributes

| Name | Description |
|----|----|
| [BUDGET](#BUDGET) |  |
| [ERROR](#ERROR) |  |
| [HELD](#HELD) |  |
| [NOT_PROVED](#NOT_PROVED) |  |
| [PROVED](#PROVED) |  |
| [QUARANTINED](#QUARANTINED) |  |
| [REFUSED](#REFUSED) |  |
| [UNSUPPORTED](#UNSUPPORTED) |  |
| [USAGE](#USAGE) |  |
| [meaning](#meaning) | The code's line in `sverify --help`. |
| [status](#status) | The code in words, such as `"not_proved"`: the JSON's [status](Node.status.md#sverify.Node.status). 0 is |

------------------------------------------------------------------------


#### BUDGET


`BUDGET=``5`


------------------------------------------------------------------------


#### ERROR


`ERROR=``8`


------------------------------------------------------------------------


#### HELD


`HELD=``7`


------------------------------------------------------------------------


#### NOT_PROVED


`NOT_PROVED=``1`


------------------------------------------------------------------------


#### PROVED


`PROVED=``0`


------------------------------------------------------------------------


#### QUARANTINED


`QUARANTINED=``6`


------------------------------------------------------------------------


#### REFUSED


`REFUSED=``4`


------------------------------------------------------------------------


#### UNSUPPORTED


`UNSUPPORTED=``3`


------------------------------------------------------------------------


#### USAGE


`USAGE=``2`


------------------------------------------------------------------------


#### meaning


The code's line in `sverify --help`.


`meaning: str`


------------------------------------------------------------------------


#### status


The code in words, such as `"not_proved"`: the JSON's [status](Node.status.md#sverify.Node.status). 0 is


`status: str`


`"ok"`, since the code alone doesn't say that anything was proved (#6325): a command that proved something says so itself.
