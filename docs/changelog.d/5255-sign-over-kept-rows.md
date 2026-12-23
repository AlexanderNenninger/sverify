### The sign of a sum over deduplicated rows is proved

`robust_on` names the engines for the sign of a `SUM`, an `AVG` or a variance of a stored column
also where the engines may keep other rows, as behind `WHERE rn = 1`, and for a sum of such sums.
The sign needs only that each value has it, whichever rows are kept. No verdict and no result
changes ([#5255](https://github.com/AlexanderNenninger/sverify/issues/5255)).
