## errors.EngineMissingError


The engine a call needs is an extra that is not installed (ruling 405):


Usage

``` python
errors.EngineMissingError()
```


one it names, as the engine to run on, the dialect to read or the semantics to verify under, or any engine, to run a plan where none is installed. The message names `pip install 'sverify[<engine>]'`. Or the engine's package is installed and has a profile that the checker in use doesn't know: the package's checker or manifest is missing (#5011). An `ImportError`.
