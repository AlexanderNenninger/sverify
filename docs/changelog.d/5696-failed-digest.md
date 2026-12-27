### A refresh whose source fails while its version is recorded changes nothing

When two sources of your own changed their column types in one refresh and the `digest` of one
raised, the refresh stopped with the new rows already in place. The next refresh could add the
other source's rows a second time. Such a refresh now leaves everything as it was before
([#5696](https://github.com/AlexanderNenninger/sverify/issues/5696)).
