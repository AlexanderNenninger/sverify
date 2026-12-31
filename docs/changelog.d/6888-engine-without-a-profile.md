### A filter on a quotient or a sum of doubles is refused on an engine without a profile

On an engine without a profile, sverify took each division of doubles as exact, and a sum's bound from the tables of other engines. So a verified run of `WHERE x / 49 >= 1` could lose a row on an engine that multiplies by the reciprocal. Now sverify assumes nothing there that the engine's own manifest doesn't state, and refuses such a plan. A manifest whose table leaves out how the engine rounds is read the same way ([#6888](https://github.com/AlexanderNenninger/sverify/issues/6888)).
