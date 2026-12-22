- Running a plan on Snowflake
  ([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359),
  [#4492](https://github.com/AlexanderNenninger/sverify/issues/4492)):
  - a result has the types the plan states: a decimal of scale 0 stays a
    decimal, where it became a 64-bit integer or failed, and a list keeps its
    element type when it is empty and its decimals' exact digits;
  - a table or column name with a double quote loads, and a qualified table
    name is read as it is loaded;
  - years before 1000 load on every platform;
  - a session whose `TIME_INPUT_FORMAT` isn't `AUTO` is refused where the plan
    relies on it, as for dates and timestamps.
- The error for an engine version outside a profile's range names one range per
  probed minor release, so it recommends no version the check rejects.
