### Migration notes come in fragments

A PR that breaks something adds its migration note as one file in `docs/upgrading.d/`, where it used to edit `docs/upgrading.md`; the release folds the files into the section for that release, as it folds the changelog. The notes already in the section stay ([#5096](https://github.com/AlexanderNenninger/sverify/issues/5096)).
